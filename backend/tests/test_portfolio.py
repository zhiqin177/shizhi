"""Synthetic metadata only. No use of actual Orca in the unit test suite."""

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import func, select

from app.api.workspace import COOKIE
from app.core.errors import AppError
from app.models.library import Project, ProjectEvent, now_ms
from app.models.workspace import CaptureBase, WorkspaceLink
from app.repositories import sessions
from app.repositories.database import database
from app.schemas.portfolio import (
    MarkFinished,
    PortfolioChoice,
    PortfolioQuestion,
    PortfolioUpdate,
    Resume,
)
from app.services.portfolio import Catalog
from app.tools import orca_catalog as local
from app.tools.orca_catalog import Unavailable, build_snapshot
from workspace_trial.web import application


def fake_data():
    now = now_ms()
    projects = [
        dict(id="kit", displayName="工具箱", sourceRepoIds=["a"], kind="git"),
        dict(id="docs", displayName="文集", sourceRepoIds=["b"], kind="folder"),
        dict(id="other", displayName="其他", sourceRepoIds=["c"], kind="git"),
        dict(id="no-areas", displayName="只有登记", sourceRepoIds=["d"], kind="git"),
    ]
    repos = [dict(id=k, hidden=k == "c") for k in "abcd"]
    slots = [
        ("sun", "晴页", "a", "kit"),
        ("rain", "雨线", "a", "kit"),
        ("leaf", "叶片", "a", "kit"),
        ("archive", "归档", "a", "kit"),
        ("sub", "文字", "b", "docs"),
        ("primary", "文集", "b", "docs"),
        ("hidden", "晴页", "c", "other"),
    ]
    records = [
        dict(
            id="r::/omitted/location/" + k,
            displayName=name,
            repoId=repo,
            instanceId="instance-" + k,
            projectId=group,
            isArchived=k == "archive",
            isMainWorktree=k == "primary",
            lastActivityAt=now,
            workspaceStatus="in-progress",
        )
        for k, name, repo, group in slots
    ]
    spaces = dict(totalCount=len(records), truncated=False, returned=len(records), records=records)
    current = {k: records[0][k] for k in ["id", "displayName", "instanceId"]}
    events = [
        dict(worktreeId=records[0]["id"], updatedAt=now, state="working"),
        dict(worktreeId=records[0]["id"], updatedAt=now, state="waiting"),
        dict(worktreeId=records[1]["id"], updatedAt=now, state="done"),
        dict(worktreeId=records[2]["id"], updatedAt=now, state="blocked"),
        dict(worktreeId="folder:standalone", updatedAt=now, state="done", folder="晴页"),
        dict(worktreeId="folder:standalone", updatedAt=now, state="done", folder="晴页"),
    ]
    return projects, repos, spaces, dict(records=events, truncated=False), current, "晴页"


class Fake:
    def __init__(self):
        self.data = fake_data()
        self.calls = 0
        self.fail = None

    def __call__(self, source):
        self.calls += 1
        if self.fail:
            raise self.fail
        return build_snapshot(*self.data)


@pytest.fixture
def service(tmp_path):
    with database(tmp_path.resolve()) as factory:
        CaptureBase.metadata.create_all(factory.kw["bind"])
        yield Catalog(factory, None, Fake())


OWNER = "reader"


def update(c, owner=OWNER):
    return c.update(owner, PortfolioUpdate(revision=c.index(owner).revision, confirm=True))


def choose(c, v, *items, remove=False, owner=OWNER):
    cmd = PortfolioChoice(
        confirm=True,
        revision=v.revision,
        action="remove" if remove else "include",
        areas=[item.id for item in items],
    )
    return c.choose(owner, cmd)


def finish(c, v, item, **options):
    return c.finish(OWNER, MarkFinished(area=item.id, revision=v.revision, confirm=True, **options))


def ask(c, v, q, item=None):
    return c.ask(
        OWNER, PortfolioQuestion(area=item.id if item else None, revision=v.revision, question=q)
    ).answer


def test_metadata_only_grouping_and_no_guess():
    p = build_snapshot(*fake_data())
    assert len(p.groups) == 4 and len(p.areas) == 8
    assert sum(x.current for x in p.areas) == 1
    assert {a.condition for a in p.areas} == {"working", "waiting", "idle", "unknown"}
    assert p.areas[0].current and p.areas[0].condition == "working"
    assert p.areas[0].group == p.areas[1].group and p.areas[0].id != p.areas[1].id
    assert p.areas[-1].independent and not p.areas[-1].group
    assert p.areas[-2].hidden and p.areas[3].archived
    assert len([a for a in p.areas if a.name == "晴页"]) == 3
    assert "/omitted/location/" not in p.model_dump_json()
    assert "instance-sun" not in p.model_dump_json()


def test_status_filter_at_cli_pipe():
    for name, (args, columns) in local.QUERIES.items():
        assert args in [
            ("project", "list"),
            ("repo", "list"),
            ("worktree", "list", "--limit", "10000"),
            ("worktree", "current"),
            ("agent", "list"),
        ]
        for disallowed in [
            "title",
            "lastAssistant",
            "preview",
            "comment",
            ".path",
            "agent read",
            "prompt",
            "history",
        ]:
            assert disallowed not in columns
        assert name in {"status", "spaces", "projects", "repos", "current"}


@pytest.mark.parametrize("key,value", [("truncated", True), ("returned", 5), ("totalCount", 0)])
def test_partial_page_is_not_a_complete_list(key, value):
    d = fake_data()
    d[2][key] = value
    with pytest.raises(Unavailable):
        build_snapshot(*d)


@pytest.mark.parametrize(
    "value",
    [
        "file:///fake",
        "/Users/example/private",
        "~",
        "http://example.org",
        "雨\u202e线",
        "名" * 121,
        "<sample>",
    ],
)
def test_sanitize_labels(value):
    d = fake_data()
    d[2]["records"][1]["displayName"] = value
    assert build_snapshot(*d).areas[1].name == "未命名工作区"


def test_missing_agent_channel_and_ambiguous_repo():
    d = list(fake_data())
    d[3] = None
    v = build_snapshot(*d)
    assert (
        not v.activity_complete and len(v.areas) == 7 and all(a.condition == "unknown" for a in v.areas)
    )
    d[2]["records"][1]["projectId"] = "docs"
    with pytest.raises(Unavailable):
        build_snapshot(*d)


def test_do_not_count_or_activate_based_on_activity_or_agent_state(service):
    assert not service.index(OWNER).snapshot and service.reader.calls == 0
    view = update(service)
    assert not view.selected and len(view.suggested) == 5
    assert all(a.board == "in-progress" for a in view.snapshot.areas if a.group)
    assert not view.milestones
    for _ in range(3):
        service.index(OWNER)
    assert service.reader.calls == 1
    a, b, c, *_ = view.snapshot.areas
    selected = choose(service, view, a, b, c)
    assert len(selected.selected) == 3 and len({x.group for x in selected.selected}) == 1
    assert len(selected.snapshot.groups) == 4
    changed = choose(service, selected, c, remove=True)
    assert [x.id for x in changed.selected] == [a.id, b.id] and c.id not in changed.suggested
    assert len(update(service).selected) == 2
    with service.db() as db:
        for model in (Project, ProjectEvent, WorkspaceLink):
            assert db.scalar(select(func.count()).select_from(model)) == 0


def test_updates_never_override_manual_status_or_create_missing_release(service):
    v = update(service)
    a, b, c, _, d, e, *_ = v.snapshot.areas
    v = choose(service, v, a, b, c, d)
    v = finish(
        service,
        v,
        d,
        project_wide=True,
        status="settled",
        released=True,
        release="V1.1",
        note="调整了导航",
    )
    v = finish(service, v, c, status="finished")
    assert [x.id for x in v.selected] == [a.id, b.id]
    assert v.milestones[0].name == "文集" and v.milestones[1].name == "叶片"
    assert not v.milestones[1].released and not v.milestones[1].release
    for area in (d, e, c):
        with pytest.raises(AppError):
            choose(service, v, area)
    for row in service.reader.data[2]["records"]:
        row["lastActivityAt"] = now_ms()
    v = update(service)
    assert not v.suggested
    assert len(v.selected) == 2 and len(v.milestones) == 2
    assert "2 项" in ask(service, v, "在做哪些项目")
    assert "4 个项目" in ask(service, v, "一共有多少个项目")
    assert "已上线" in ask(service, v, "文集进度如何") and "调整了导航" in ask(service, v, "记录", e)
    assert "已完成" in ask(service, v, "叶片的版本？") and "已上线" not in ask(
        service, v, "叶片的版本？"
    )
    assert "叶片" not in ask(service, v, "哪些项目已上线？")
    assert "无法" in ask(service, v, "到哪了？", b)
    assert "活动不代表" in ask(service, v, "今天更新的项目")
    assert "改动" in ask(service, v, "帮我移除晴页")
    assert service.reader.calls == 2
    assert service.index(OWNER) == v


def test_version_history_when_reopened(service):
    v = update(service)
    a = v.snapshot.areas[0]
    v = finish(service, v, a, status="settled", released=True, release="1.0")
    mark = v.milestones[0]
    with pytest.raises(AppError):
        service.resume(OWNER, Resume(revision=v.revision, confirm=True, area=a.id, confirmed_at=0))
    v = service.resume(
        OWNER, Resume(revision=v.revision, confirm=True, area=a.id, confirmed_at=mark.confirmed_at)
    )
    assert v.selected == [a] and v.milestones[0].resumed_at
    assert "1.0" in ask(service, v, "上次版本是多少", a)
    v = finish(service, v, a, release="1.1", status="finished")
    assert [m.release for m in v.milestones] == ["1.0", "1.1"]


@pytest.mark.parametrize("bad_index", [3, 6])
def test_unselectable_areas_batch_rolls_back(service, bad_index):
    v = update(service)
    with pytest.raises(AppError):
        choose(service, v, v.snapshot.areas[1], v.snapshot.areas[bad_index])
    assert not service.index(OWNER).selected


def test_isolation_and_stale_selection(service):
    v = update(service)
    a = v.snapshot.areas[0]
    with pytest.raises(AppError):
        choose(service, v, a, owner="other")
    assert service.index("other").snapshot is None
    choose(service, v, a)
    with pytest.raises(AppError):
        finish(service, v, a)
    with pytest.raises(AppError):
        service.update(OWNER, PortfolioUpdate(confirm=True, revision=v.revision))
    assert service.reader.calls == 1


@pytest.mark.parametrize(
    "error", [Unavailable(), Unavailable("incomplete"), TimeoutError(), OSError("hidden")]
)
def test_unavailable_does_not_wipe_previous_snapshot(service, error):
    v = update(service)
    v = choose(service, v, v.snapshot.areas[0])
    service.reader.fail = error
    down = update(service)
    assert down.issue and down.selected == v.selected and down.snapshot == v.snapshot
    assert "上次保存" in ask(service, down, "在做哪些")
    service.reader.fail = None
    assert not update(service).issue


def test_disappearing_workspace_not_reassigned_by_name(service):
    v = update(service)
    a = v.snapshot.areas[0]
    v = choose(service, v, a)
    service.reader.data[2]["records"][0]["instanceId"] = "new"
    v = update(service)
    assert v.unavailable == [a.id] and not v.snapshot.areas[0].current
    assert v.snapshot.areas[0].id != a.id and v.selected == [a]
    v = choose(service, v, a, remove=True)
    assert not v.selected


def test_clear_uses_tombstone_and_cannot_cross_users(service):
    v = update(service)
    other = update(service, "other")
    cmd = PortfolioUpdate(confirm=True, revision=v.revision)
    v = service.clear(OWNER, cmd)
    assert not v.snapshot and not v.selected and not v.milestones and v.revision > cmd.revision
    assert service.index("other") == other
    with pytest.raises(AppError):
        service.clear(OWNER, cmd)


def test_invalid_release_rejected(service):
    v = update(service)
    a = v.snapshot.areas[0]
    with pytest.raises(AppError):
        finish(service, v, a, note="https://example.org")
    with pytest.raises(ValidationError):
        finish(service, v, a, release="not-a-version")
    assert not service.index(OWNER).milestones


def test_catalog_application_security_and_restart(tmp_path, monkeypatch):
    monkeypatch.delenv("SHIZHI_INSTANCE_DIR", raising=False)

    def client():
        return TestClient(
            application(None, tmp_path.resolve() / "trial"),
            base_url="http://127.0.0.1:8477",
            client=("127.0.0.1", 41333),
            headers={"X-Shizhi-Action": "1"},
        )

    fake = Fake()
    prefix = "/api/v1/workspace/portfolio"
    with client() as c:
        state = c.app.state
        state.catalog.reader = fake
        assert c.get(prefix).status_code == 401
        cfg = state.config.read()
        token = sessions.login(state.db, cfg.invite, cfg.invite)
        c.cookies.set(COOKIE, token)
        assert c.get(prefix).json()["snapshot"] is None and not fake.calls
        for body in (
            {"revision": 0, "confirm": False},
            {"revision": 0, "confirm": 1},
            {"revision": 0, "confirm": True, "source": "somewhere"},
            {"revision": 0, "confirm": True, "owner": "any"},
        ):
            assert c.post(prefix + "/update", json=body).status_code == 422
        assert fake.calls == 0
        s = c.post(prefix + "/update", json={"confirm": True, "revision": 0}).json()
        k = s["snapshot"]["areas"][0]["id"]
        decision = {"revision": s["revision"], "action": "include", "areas": [k], "confirm": True}
        assert c.post(prefix + "/select", json=decision).is_success
        assert c.post(prefix + "/select", json=decision).status_code == 409
    with client() as c:
        c.cookies.set(COOKIE, token)
        saved = c.get(prefix).json()
        assert saved["selected"][0]["id"] == k and len(saved["snapshot"]["groups"]) == 4
        assert fake.calls == 1


def test_complete_without_release_stays_unverified(service):
    v = update(service)
    item = v.snapshot.areas[1]
    v = finish(service, v, item, status="finished")
    assert "是否上线还没有确认" in ask(service, v, item.name + "上线了吗？")
    assert "没有记录版本号" in ask(service, v, "那个版本怎么样", item)
    assert "已上线" not in ask(service, v, "有没有发布？", item)


def test_truncated_activity_does_not_hide_previously_visible_folders(service):
    old = update(service)
    service.reader.data[3]["truncated"] = True
    new = update(service)
    assert new.issue == "incomplete" and new.snapshot == old.snapshot
    assert sum(a.independent for a in new.snapshot.areas) == 1


def test_read_pipeline_only_returns_metadata(monkeypatch, tmp_path):
    import json

    if not local.JQ.is_file():
        pytest.skip("Mac metadata filter is unavailable")
    cli = tmp_path / "metadata"
    reply = {
        "result": {
            "agents": [
                dict(
                    worktreeId="abc",
                    hostId="local",
                    title="hidden-title",
                    state="working",
                    updatedAt=12,
                    lastAssistantMessage="hidden-text",
                    workspace="not-a-folder",
                ),
                dict(
                    worktreeId="folder:a",
                    hostId="local",
                    title="hidden-title",
                    state="waiting",
                    updatedAt=15,
                    workspace="演练",
                ),
                dict(worktreeId="remote", hostId="elsewhere", state="working", updatedAt=18),
            ],
            "truncated": False,
        }
    }
    cli.write_text("#!/bin/sh\ncat <<'ENDJSON'\n" + json.dumps(reply) + "\nENDJSON\n")
    cli.chmod(0o700)
    monkeypatch.setattr(local, "LOCAL_CLI", cli)
    data = local.read_fields("status")
    assert data == {
        "truncated": False,
        "records": [
            {"worktreeId": "abc", "state": "working", "updatedAt": 12, "folder": None},
            {"worktreeId": "folder:a", "state": "waiting", "updatedAt": 15, "folder": "演练"},
        ],
    }
