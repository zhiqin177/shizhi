"""Pick once in a synthetic desktop session, with no Finder, account, or real app."""

import json

import pytest
import test_project_onboarding as onboarding
from conftest import sign_in
from library_support import call, wait
from test_project_daily import local
from test_project_folder import follow
from test_project_index import API, code, counts, decide, pick
from test_project_onboarding import no_sync, recognize, record, selected, start

from app.models.library import Source
from app.repositories.owned import writing
from app.tools import orca_catalog, project_folder

user_app = onboarding.user_app
SCOPE = "follow_selected_once"


def request(rows, scope=SCOPE):
    groups = {}
    for row in rows:
        key = row["source_id"]
        groups.setdefault(key, dict(source_id=key, version=row["version"], ids=[]))["ids"].append(
            row["id"]
        )
    return dict(confirm=True, scope=scope, selected=list(groups.values()))


def direct(t, rows, status=200, **changes):
    return call(t, API + "/import", "POST", status, **{**request(rows), **changes})


@pytest.mark.parametrize("first", [True, False], ids=["first-connect", "existing-grants"])
def test_selected_projects_go_straight_to_reading_without_a_second_picker(
    user_app, tmp_path, monkeypatch, first
):
    t = user_app
    parent = tmp_path / "工作组"
    a = code(parent, "轻云")
    b = code(parent, "不选这个")
    record(tmp_path, "codex", a)
    record(tmp_path, "claude", a)
    record(tmp_path, "codex", b, 2)
    monkeypatch.setattr(project_folder, "scan_root", lambda *args: pytest.fail("no workspace scan"))
    if first:
        receipt = start(t, "codex", "claude")
        for source in receipt["sources"]:
            assert wait(t, source["recent"])["state"] in {"done", "partial"}
        hints = receipt["projects"]
    else:
        hints = recognize(t, no_sync(t, "codex", "claude"))
    rows = next(g["items"] for g in hints["groups"] if g["name"] == "轻云")
    assert len(rows) == 2 and len(selected(hints)) == 3
    assert counts(t) == [0, 0, 0]
    visited = set()
    pin = project_folder.pinned_directory

    def only_selected(path):
        visited.add(str(path))
        assert str(path) == str(a)
        return pin(path)

    monkeypatch.setattr(project_folder, "pinned_directory", only_selected)
    out = direct(t, rows)
    assert visited == {str(a)}
    assert counts(t) == [0, 0, 1]
    [project] = call(t, "reading/projects")["projects"]
    assert project["name"] == "轻云" and project["state"] == "active"
    assert out == {
        "schema_version": "project.import.v1",
        "results": [
            {"hint_ids": [h["id"] for h in rows], "status": "added", "project_id": project["id"]}
        ],
    }
    assert str(tmp_path) not in str(out)
    assert not call(t, API)["roots"]


def test_exact_selected_group_and_cookie_are_required_before_io(user_app, tmp_path, monkeypatch):
    t = user_app
    a = code(tmp_path)
    record(tmp_path, "codex", a)
    record(tmp_path, "claude", a)
    sources = no_sync(t, "codex", "claude")
    rows = selected(recognize(t, sources))
    first, second = rows
    monkeypatch.setattr(
        project_folder, "inspect_offers", lambda *args: pytest.fail("no authorized choices")
    )
    for change in [
        dict(confirm=False),
        dict(confirm=1),
        dict(scope="follow_all"),
        dict(location=str(a)),
        dict(path=str(a)),
        dict(selected=[]),
        dict(selected=request([first, first])["selected"]),
        dict(scope="follow_separately_once"),
        dict(scope="save_candidate_once"),
        dict(selected=[dict(request([first])["selected"][0], path=str(a))]),
    ]:
        direct(t, rows, 422, **change)
    for bad in [dict(first, id="Z" * 43), dict(first, source_id=second["source_id"])]:
        assert direct(t, [bad], 409)["error"]["code"] == "project_list_stale"
    direct(t, [first], 409, scope="follow_separately_once")
    direct(t, [second], 409, scope="save_candidate_once")
    call(t, API + "/import?directory=fake", "POST", 422, **request(rows))
    call(t, "session", "DELETE")
    direct(t, rows, 401)
    sign_in(t.client)
    assert direct(t, rows, 409)["error"]["code"] == "project_list_stale"
    assert counts(t) == [0, 0, 0]


def test_mixed_batch_keeps_success_and_cannot_follow_weak_or_noncode(user_app, tmp_path):
    t = user_app
    directory = tmp_path / "限定"
    good = code(directory, "日记")
    doc = code(directory, "只有文档", "PRD.md")
    lone = code(directory, "小脚本", "help.py")
    missing = directory / "已迁移"
    link = directory / "链接"
    link.symlink_to(good, target_is_directory=True)
    for i, p in enumerate([good, doc, lone, missing, link], 1):
        record(tmp_path, "codex", p, i, age=i * 100)
    refs = no_sync(t, "codex")
    rows = selected(recognize(t, refs))
    assert len(rows) == 5
    out = direct(t, rows)
    assert [r["status"] for r in out["results"]] == [
        "added",
        "missing",
        "weak",
        "unavailable",
        "unavailable",
    ]
    assert counts(t) == [0, 0, 1]
    assert direct(t, rows, 409)["error"]["code"] == "project_list_stale"
    direct(t, [rows[2]], 409, scope="follow_separately_once")
    [candidate] = direct(t, [rows[2]], scope="save_candidate_once")["results"]
    assert candidate["status"] == "candidate"
    assert call(t, "projects/" + candidate["project_id"])["state"] == "candidate"
    assert counts(t) == [0, 0, 2]
    assert len(call(t, "reading/projects")["projects"]) == 2
    assert [p["name"] for p in call(t, "reading/projects")["projects"] if p["following"]] == ["日记"]
    assert str(tmp_path) not in str(out)


def test_different_roots_same_name_need_individual_decisions_and_never_merge(user_app, tmp_path):
    t = user_app
    roots = [code(tmp_path / str(i), "云舟") for i in range(2)]
    for i, root in enumerate(roots):
        record(tmp_path, "codex", root, i + 1, age=1000 * i)
    rows = selected(recognize(t, no_sync(t, "codex")))
    assert len(rows) == 2
    assert [r["status"] for r in direct(t, rows)["results"]] == ["similar", "similar"]
    assert not call(t, "projects")["projects"]
    ids = [direct(t, [r], scope="follow_separately_once")["results"][0]["project_id"] for r in rows]
    assert len(set(ids)) == 2 and all(ids)
    assert counts(t) == [0, 0, 2]
    assert {p["id"] for p in call(t, "reading/projects")["projects"]} == set(ids)


def test_review_offer_is_pinned_to_the_previously_checked_directory(user_app, tmp_path):
    t = user_app
    root = code(tmp_path, "原项目", "script.py")
    record(tmp_path, "codex", root)
    rows = selected(recognize(t, no_sync(t, "codex")))
    assert direct(t, rows)["results"][0]["status"] == "weak"
    root.rename(tmp_path / "移走")
    code(tmp_path, "原项目", "script.py")
    assert direct(t, rows, scope="save_candidate_once")["results"][0]["status"] == "changed"
    assert not call(t, "projects")["projects"]


def test_earlier_pause_and_ignore_are_not_reversed(user_app, tmp_path, monkeypatch):
    t = user_app
    root = tmp_path / "自选"
    a = code(root, "一号")
    b = code(root, "二号", "frontend/mobile.ts")
    record(tmp_path, "codex", a, 1)
    record(tmp_path, "codex", b, 2, age=400)
    refs = no_sync(t, "codex")
    enrolled = pick(t, monkeypatch, root)
    decide(t, enrolled, "二号", "ignore")
    rows = selected(recognize(t, refs))
    x, y = direct(t, rows)["results"]
    assert (x["status"], y["status"]) == ("added", "ignored")
    again = selected(recognize(t, refs))
    assert [s["status"] for s in direct(t, again)["results"]] == ["existing", "ignored"]
    [saved] = call(t, "reading/projects")["projects"]
    paused = follow(t, saved, value=False)["project"]
    out = direct(t, selected(recognize(t, refs)))
    assert [s["status"] for s in out["results"]] == ["inactive", "ignored"]
    assert call(t, "projects/" + saved["id"])["version"] == paused["version"]
    assert not call(t, "reading/projects")["projects"][0]["following"]
    assert counts(t) == [1, 2, 1]


@pytest.mark.parametrize("when", ["before", "during", "owner", "logout", "expired", "mode"])
def test_grants_checked_before_and_during_selection(user_app, tmp_path, monkeypatch, when):
    t = user_app
    root = code(tmp_path, "青山")
    record(tmp_path, "codex", root)
    [source] = no_sync(t, "codex")
    rows = selected(recognize(t, [source]))

    def revoke():
        with writing(t.state.db) as db:
            src = db.get(Source, source["id"])
            if when == "owner":
                src.owner_id = "fictional-other"
            else:
                src.enabled = False
                src.touch()

    visit = project_folder._inspect
    calls = []

    def intercept(*a, **kw):
        calls.append(1)
        assert when in {"during", "logout"} and len(calls) == 1
        proof = visit(*a, **kw)
        if when == "logout":
            call(t, "session", "DELETE")
        else:
            revoke()
        return proof

    monkeypatch.setattr(project_folder, "_inspect", intercept)
    if when in {"owner", "before"}:
        revoke()
    elif when == "expired":
        [offer] = t.state.project_offers._batches.values()
        offer.expires = 0
    elif when == "mode":
        monkeypatch.setattr(t.state, "demonstration", True)
    status = {"owner": 404, "logout": 401, "mode": 403}.get(when, 409)
    direct(t, rows, status)
    assert len(calls) == int(when in {"during", "logout"})
    assert counts(t) == [0, 0, 0]


def test_realistic_local_registration_resolves_but_neither_name_nor_hidden_worktrees_do(
    user_app, tmp_path, monkeypatch
):
    t = user_app
    main = code(tmp_path, "selected-repo")
    alternative = code(tmp_path, "旁支")
    wrong = code(tmp_path, "隐藏")
    refs = no_sync(t, "orca")
    groups = [
        {"id": p, "displayName": n, "sourceRepoIds": [p]}
        for p, n in zip(["p", "q", "h"], ["读书", "登记", "秘密"], strict=True)
    ]
    repos = [dict(id=p, hidden=p == "h") for p in ["p", "q", "h"]]
    now = local("2026-12-31 16:00")
    spaces = [
        dict(
            id=key,
            instanceId="i" + str(i),
            projectId=repo,
            repoId=repo,
            displayName="虚构分支",
            isArchived=False,
            isMainWorktree=i != 1,
            lastActivityAt=now - i * 100,
        )
        for i, (repo, key) in enumerate(
            [
                ("p", f"p::{main}"),
                ("p", f"p::{alternative}"),
                ("q", f"bad::{alternative}"),
                ("h", f"h::{wrong}"),
            ]
        )
    ]
    table = {
        "projects": groups,
        "repos": repos,
        "spaces": dict(records=spaces, truncated=False, totalCount=4, returned=4),
    }
    monkeypatch.setattr(orca_catalog, "read_fields", lambda k, **kw: table[k])
    hints = recognize(t, refs)
    assert [g["name"] for g in hints["groups"]] == ["读书", "登记"]
    assert str(tmp_path) not in str(hints)
    rows = selected(hints)
    original = project_folder.pinned_directory

    def visit(path):
        assert str(path) == str(main)
        return original(path)

    monkeypatch.setattr(project_folder, "pinned_directory", visit)
    out = direct(t, rows)
    assert [r["status"] for r in out["results"]] == ["added", "registered"]
    assert [p["name"] for p in call(t, "reading/projects")["projects"]] == ["读书"]
    assert counts(t) == [0, 0, 1]
    spaces[3]["instanceId"] = spaces[0]["instanceId"]
    ambiguous = recognize(t, refs)
    assert not ambiguous["groups"]
    assert ambiguous["providers"][0]["status"] == "unavailable"


def test_full_selection_fits_gateway_and_each_folder_is_durable_once(user_app, tmp_path):
    t = user_app
    for i in range(64):
        p = code(tmp_path, f"星空{i:02}")
        for app in ("codex", "claude"):
            record(tmp_path, app, p, i + 1, age=200 * i)
    refs = no_sync(t, "codex", "claude")
    rows = selected(recognize(t, refs))
    assert len(rows) == 128 and len(json.dumps(request(rows)).encode()) < 8192
    out = direct(t, rows)
    assert len(out["results"]) == 64
    assert all(r["status"] == "added" and len(r["hint_ids"]) == 2 for r in out["results"])
    assert len({r["project_id"] for r in out["results"]}) == 64
    assert counts(t) == [0, 0, 64]
    assert not call(t, API)["roots"]


def contents(t, rows, status=200, **changes):
    payload = request(rows, "inspect_contents_once")
    return call(t, API + "/contents", "POST", status, **{**payload, **changes})


@pytest.mark.parametrize("linked", [False, True])
def test_application_supplies_a_container_instead_of_a_project(user_app, tmp_path, monkeypatch, linked):
    t = user_app
    parent = tmp_path / "研究组"
    area = parent / "工作目录"
    one = code(area / "projects", "研究一")
    code(area / "projects", "研究二", "src/two.js")
    code(area / "projects", "只有说明", "PRD.md")
    code(parent, "外部项目")
    if linked:
        (area / ".git").write_text("do not open this")
    record(tmp_path, "codex", area)
    rows = selected(recognize(t, no_sync(t, "codex")))
    assert len(rows) == 1
    # No broad scan just because an application reported a directory.
    with monkeypatch.context() as patch:
        patch.setattr(project_folder, "scan_root", lambda *a, **kw: pytest.fail("no consent yet"))
        contents(t, rows, 409)
        reply = direct(t, rows)
    assert reply["results"][0]["status"] == "container"
    assert counts(t) == [0, 0, 0]
    contents(t, rows, 422, location=str(parent))
    contents(t, rows, 422, confirm=False)
    contents(t, rows, 422, scope="follow_selected_once")
    with monkeypatch.context() as patch:
        pin = project_folder.pinned_directory

        def only_here(path):
            assert str(path) == str(area)
            return pin(path)

        patch.setattr(project_folder, "pinned_directory", only_here)
        children = contents(t, rows)
    assert {g["name"] for g in children["groups"]} == {"研究一", "研究二"}
    assert str(tmp_path) not in str(children)
    assert counts(t) == [0, 0, 0]
    second = [g["items"][0] for g in children["groups"] if g["name"] == "研究二"]
    first = [g["items"][0] for g in children["groups"] if g["name"] == "研究一"]
    assert direct(t, second)["results"][0]["status"] == "added"
    one.rename(area / "移走")
    code(area / "projects", "研究一")
    assert direct(t, first)["results"][0]["status"] == "changed"
    assert [p["name"] for p in call(t, "reading/projects")["projects"]] == ["研究二"]
    assert counts(t) == [0, 0, 1]
    contents(t, rows, 409)


def test_app_container_change_prevents_scanning_other_directory(user_app, tmp_path):
    t = user_app
    root = tmp_path / "选中位置"
    code(root, "产品甲")
    record(tmp_path, "claude", root)
    rows = selected(recognize(t, no_sync(t, "claude")))
    assert direct(t, rows)["results"][0]["status"] == "container"
    root.rename(tmp_path / "另一个位置")
    code(root, "产品乙")
    assert contents(t, rows, 409)["error"]["code"] == "project_root_changed"
    assert counts(t) == [0, 0, 0]


def test_restart_preserves_the_project_but_not_unfinished_selections(paths, tmp_path, monkeypatch):
    from test_app_discovery import MENU, allow, sandbox, signed

    from app.tools import histories

    location = code(tmp_path / "私有父目录", "安静阅读")
    other = code(tmp_path, "未确认")
    record(tmp_path, "codex", location, 1)
    record(tmp_path, "codex", other, 2, age=50)
    monkeypatch.setattr(histories, "location", lambda kind: tmp_path / kind)

    def never(*a, **kwargs):
        pytest.fail("no picker or automatic file access")

    monkeypatch.setattr(project_folder, "select_folder", never)
    monkeypatch.setattr(project_folder, "select_root", never)
    with signed(sandbox(paths, lambda _: (MENU, False))) as t:
        t.discovered = allow(t)
        both = selected(recognize(t, no_sync(t, "codex")))
        assert len(both) == 2
        first = direct(t, both[:1])["results"][0]
        assert first["status"] == "added"
        view = call(t, "reading/projects")["projects"]
        assert view[0]["folder_check"]["state"] == "verified"
        assert view[0]["following"] and view[0]["name"] == "安静阅读"
        assert str(tmp_path) not in str(view)
    assert not t.state.project_offers._batches
    files = [
        p for p in paths.data.rglob("*") if p.is_file() and p.suffix in (".sqlite3", ".db", ".sqlite")
    ]
    assert files
    for dbfile in files:
        raw = dbfile.read_bytes()
        assert str(location).encode() not in raw
        assert b"fictional source not to be read" not in raw
        assert b"forecast.py" not in raw
    monkeypatch.setattr(histories, "location", never)
    monkeypatch.setattr(project_folder, "inspect_offers", never)
    with signed(sandbox(paths, lambda _: (MENU, False))) as reopened:
        reopened.state.scheduler.check_due()
        assert call(reopened, "reading/projects")["projects"] == view
        assert not call(reopened, API + "/daily")["roots"]
        assert direct(reopened, both[1:], 409)["error"]["code"] == "project_list_stale"
        assert counts(reopened) == [0, 0, 1]


def test_changed_source_metadata_and_busy_state_cannot_leave_half_a_project(
    user_app, tmp_path, monkeypatch
):
    t = user_app
    root = code(tmp_path, "大海")
    record(tmp_path, "claude", root)
    rows = selected(recognize(t, no_sync(t, "claude")))
    with t.state.project_picker:
        assert direct(t, rows, 409)["error"]["code"] == "project_picker_busy"
    inspect = project_folder.inspect_offers
    visits = []

    def altered(*args, **kwargs):
        found = inspect(*args, **kwargs)
        if not visits:
            code(tmp_path, "大海", "engine/more.ts")
        visits.append(1)
        return found

    monkeypatch.setattr(project_folder, "inspect_offers", altered)
    [item] = direct(t, rows)["results"]
    assert item["status"] == "changed" and len(visits) == 2
    assert not call(t, "projects")["projects"]
    assert counts(t) == [0, 0, 0]


def test_four_more_apps_converge_on_exactly_one_real_project(user_app, tmp_path):
    import sqlite3
    from contextlib import closing

    import zstandard

    t = user_app
    root = code(tmp_path, "山风")
    clock = onboarding.NOW
    record(tmp_path, "workbuddy", root, fields={"type": "message", "role": "user", "cwd": str(root)})
    gem = tmp_path / "gemini_history/label/chats/session-2026-01-02.json"
    gem.parent.mkdir(parents=True)
    gem.write_text(json.dumps({"messages": [], "cwd": str(root)}))
    deep = tmp_path / "deepseek_history/label/s1/session.v4.jsonl.zstd"
    deep.parent.mkdir(parents=True)
    deep.write_bytes(
        zstandard.ZstdCompressor().compress(
            (json.dumps({"type": "session", "cwd": str(root)}) + "\n").encode()
        )
    )
    with closing(sqlite3.connect(tmp_path / "qwen_history")) as db, db:
        db.execute("CREATE TABLE chats(id TEXT, deleted_at INTEGER, updated_at INTEGER, cwd TEXT)")
        db.execute("INSERT INTO chats VALUES (?,?,?,?)", ("synthetic", None, clock - 500, str(root)))
    hints = recognize(t, no_sync(t, "workbuddy", "qwen", "gemini_cli", "deepseek", "grok"))
    refs = selected(hints)
    assert len(refs) == 4
    assert {i["app"] for i in hints["groups"][0]["items"]} == {
        "workbuddy",
        "qwen",
        "gemini_cli",
        "deepseek",
    }
    [added] = direct(t, refs)["results"]
    assert added["status"] == "added" and len(added["hint_ids"]) == 4
    assert counts(t) == [0, 0, 1]


def test_a_failed_write_rolls_back_whole_batch_and_never_creates_an_extra_event(
    user_app, tmp_path, monkeypatch
):
    from app.core.errors import AppError
    from app.services import projects

    t = user_app
    for i in (1, 2):
        record(tmp_path, "codex", code(tmp_path, f"虚构{i}号"), i)
    refs = no_sync(t, "codex")
    rows = selected(recognize(t, refs))
    original = projects.create
    calls = []

    def abort(*a, **kw):
        calls.append(1)
        if len(calls) == 2:
            raise AppError("project_bound", "虚构冲突", 409)
        return original(*a, **kw)

    with monkeypatch.context() as patch:
        patch.setattr(projects, "create", abort)
        assert direct(t, rows, 409)["error"]["code"] == "project_bound"
    assert len(calls) == 2
    assert counts(t) == [0, 0, 0] and not call(t, "projects")["projects"]
    assert len(direct(t, rows)["results"]) == 2
    assert counts(t) == [0, 0, 2]
    saved = call(t, "reading/projects")
    assert all(i["status"] == "existing" for i in direct(t, selected(recognize(t, refs)))["results"])
    assert saved == call(t, "reading/projects")


@pytest.mark.parametrize("stage", ["scan", "child"])
def test_selected_container_loses_access_if_source_disabled(user_app, tmp_path, monkeypatch, stage):
    t = user_app
    root = tmp_path / "授权位置"
    code(root, "产品甲")
    record(tmp_path, "claude", root)
    [app] = no_sync(t, "claude")
    rows = selected(recognize(t, [app]))
    assert direct(t, rows)["results"][0]["status"] == "container"

    def revoke():
        with writing(t.state.db) as db:
            src = db.get(Source, app["id"])
            src.enabled = False
            src.touch()

    if stage == "scan":
        original = project_folder.scan_root

        def finish(*args):
            scanned = original(*args)
            revoke()
            return scanned

        monkeypatch.setattr(project_folder, "scan_root", finish)
        fault = contents(t, rows, 409)
    else:
        children = contents(t, rows)
        revoke()
        monkeypatch.setattr(project_folder, "inspect_offers", lambda *_: pytest.fail("revoked"))
        fault = direct(t, selected(children), 409)
    assert "产品甲" not in str(fault) and fault["error"]["code"] == "stale_version"
    assert counts(t) == [0, 0, 0]
