"""Disposable workspaces, SQLite and an in-memory HTTP client. Never open a native picker."""

import os
import shutil

import pytest
from conftest import sign_in
from library_support import call, consent, project
from test_project_folder import desktop
from test_project_index import API, act, code, counts, decide, pick, read

from app.core.errors import conflict
from app.models.project_index import ProjectRoot
from app.repositories.owned import writing
from app.services import projects
from app.services.project_index import INTERVAL
from app.tools import project_folder


def choices(t):
    return call(t, API + "/choices")["roots"]


def pending(t):
    return call(t, API + "/pending")["count"]


def add(t, root, ids, status=200):
    return act(t, root, "add-candidates", status, entry_ids=ids)


def test_one_workspace_stable_metadata_time_order_and_atomic_subset(paths, tmp_path, monkeypatch):
    folder = tmp_path / "虚构项目集"
    for i in range(64):
        name = f"工具{i:02}"
        product = code(folder / "虚构一组" / "projects", name)
        stamp = 0 if i == 0 else 1_700_000_000 + i // 2
        os.utime(product / "engine/forecast.py", (stamp, stamp + (0.125 * (i % 2))))
    with desktop(paths) as t:
        assert pending(t) == 0
        root = pick(t, monkeypatch, folder)
        assert "parent_name" not in root["entries"][0]
        (view,) = choices(t)
        assert view["id"] == root["id"] and view["version"] == 1
        assert pending(t) == 64
        assert str(folder) not in str(view) and "forecast.py" not in str(view)
        assert "fictional source" not in str(view) and "/" not in str(view)
        assert [e["name"] for e in view["entries"][:4]] == ["工具62", "工具63", "工具60", "工具61"]
        assert view["entries"][-1]["latest_at"] is None
        assert all(
            e["parent_name"] == "虚构一组" and e["source_count"] == 1 and e["batch_block"] is None
            for e in view["entries"]
        )
        assert [view] == choices(t)
        selected = [e["id"] for e in view["entries"][:53]]
        result = add(t, root, selected)
        assert result["version"] == 2
        assert {e["id"] for e in result["entries"] if e["state"] == "linked"} == set(selected)
        assert pending(t) == 11
        assert add(t, root, selected, 409) == "stale_version"
        assert add(t, result, selected, 409) == "stale_preview"
        assert not t.state.accounts.calls and not call(t, "sources")
    with desktop(paths) as t:
        cards = call(t, "reading/projects")["projects"]
        assert len(cards) == 53 and pending(t) == 11 and counts(t) == [1, 64, 53]
        for p in cards:
            assert p["state"] == "candidate" and p["folder_check"]["state"] == "verified"
            assert not any(p[k] for k in ("following", "recorded_status", "stage", "next_step", "due"))


def test_similar_weak_and_cross_workspace_rows_require_individual_review(paths, tmp_path, monkeypatch):
    root_path = tmp_path / "虚构制品"
    product = code(root_path / "甲组" / "projects", "同名")
    code(root_path / "乙组" / "projects", "同名")
    code(root_path, "调色助手", "only.py")
    code(root_path, "已有")
    code(root_path, "明确")
    code(root_path, "相近甲")
    code(root_path, "相近甲", "src/more.py")
    shutil.copytree(root_path / "相近甲", root_path / "相近乙")
    with desktop(paths) as t:
        before = project(t, "已有", follow=False)
        root = pick(t, monkeypatch, root_path)
        (view,) = choices(t)
        rows = view["entries"]
        assert len(rows) == 7
        assert {r["parent_name"] for r in rows if r["name"] == "同名"} == {"甲组", "乙组"}
        allowed = next(r["id"] for r in rows if r["name"] == "明确")
        for r in rows:
            if r["id"] == allowed:
                assert not r["batch_block"]
                continue
            assert r["batch_block"] == ("weak" if r["name"] == "调色助手" else "similar")
            assert add(t, root, [allowed, r["id"]], 409) == "stale_preview"
        other_path = tmp_path / "虚构另一处"
        code(other_path, "明确")
        extra = pick(t, monkeypatch, other_path)
        assert add(t, root, [allowed], 409) == "stale_preview"
        assert add(t, root, [extra["entries"][0]["id"]], 409) == "stale_preview"
        assert read(t)[1] == root and counts(t) == [2, 8, 0]
        assert product.exists()
        bound = decide(
            t, root, "已有", "bind", project_id=before["id"], project_version=before["version"]
        )
        assert pending(t) == 7
        decide(t, bound, "调色助手", "add", weak_confirmed=True)
        assert pending(t) == 6


def test_pending_survives_later_checks_and_never_reopens_ignored_or_linked(
    paths, tmp_path, monkeypatch
):
    folder = tmp_path / "虚构工作区"
    code(folder)
    now = 1_798_411_200_000
    with desktop(paths, clock=lambda: now) as t:
        root = pick(t, monkeypatch, folder, automatic=True)
        assert pending(t) == 1
        root = decide(t, root, "风筝", "ignore")
        assert pending(t) == 0
    code(folder, "虚构星图")
    with desktop(paths, clock=lambda: now) as t:
        now += INTERVAL
        t.state.scheduler.projects_due(t.state.scheduler.stop)
        assert pending(t) == 1 and not call(t, "projects")["projects"]
        root = decide(t, read(t)[0], "虚构星图", "add")
        assert pending(t) == 0
        code(folder, "虚构海图")
        root = act(t, root, "refresh")
        assert pending(t) == 1
    with desktop(paths, clock=lambda: now) as t:
        monkeypatch.setattr(project_folder, "scan_root", lambda *_: pytest.fail("badge rescanned"))
        assert pending(t) == 1
        restored = decide(t, root, "风筝", "restore")
        assert pending(t) == 2
        act(t, restored, "revoke")
        assert pending(t) == 0 and not choices(t)
        assert len(call(t, "projects")["projects"]) == 1


@pytest.mark.parametrize("kind", ["logout", "revoke", "changed", "duplicate", "write_failure"])
def test_late_changes_roll_back_whole_batch(paths, tmp_path, monkeypatch, kind):
    folder = tmp_path / "虚构复核"
    code(folder)
    code(folder, "地图")
    with desktop(paths) as t:
        root = pick(t, monkeypatch, folder)
        ids = [r["id"] for r in root["entries"]]
        inspect = project_folder.inspect_members
        create = projects.create

        def interrupt(*args):
            result = inspect(*args)
            if kind == "logout":
                call(t, "session", "DELETE")
            if kind == "revoke":
                act(t, root, "revoke")
            if kind == "duplicate":
                project(t, "地图", follow=False)
            return result

        def fail_second(db, owner, data, **kwargs):
            if data.name == root["entries"][1]["name"]:
                raise conflict()
            return create(db, owner, data, **kwargs)

        monkeypatch.setattr(project_folder, "inspect_members", interrupt)
        if kind == "changed":
            code(folder, "地图", "src/extra.ts")
        if kind == "write_failure":
            monkeypatch.setattr(projects, "create", fail_second)
        error = add(t, root, ids, 401 if kind == "logout" else 409)
        assert error == {"logout": "login_required", "revoke": "project_scan_revoked"}.get(
            kind, "stale_preview"
        )
        if kind == "logout":
            sign_in(t.client)
        if kind == "duplicate":
            (other,) = call(t, "projects")["projects"]
            entry = next(e for e in root["entries"] if e["name"] == "地图")
            entry["possible_ids"] = [other["id"]]
        assert read(t) == ([] if kind == "revoke" else [root])
        assert counts(t)[-1] == 0
        assert len(call(t, "projects")["projects"]) == int(kind == "duplicate")


def test_malformed_requests_wrong_owner_and_overlap_never_scan(paths, tmp_path, monkeypatch):
    folder = tmp_path / "虚构重叠"
    a = code(folder)
    code(folder, "另一项")
    with desktop(paths) as t:
        first = pick(t, monkeypatch, a)
        root = pick(t, monkeypatch, folder)
        monkeypatch.setattr(
            project_folder, "inspect_members", lambda *_: pytest.fail("unexpected access")
        )
        row = root["entries"][0]
        assert choices(t)[0]["entries"][0]["batch_block"] == "overlap"
        assert add(t, root, [row["id"]], 409) == "stale_preview"
        endpoint = API + "/" + root["id"] + "/add-candidates"
        body = {**consent(root), "entry_ids": [row["id"]]}
        for change in (
            {"confirm": 1},
            {"confirm": False},
            {"version": True},
            {"entry_ids": []},
            {"entry_ids": [row["id"]] * 2},
            {"entry_ids": [f"{i:032x}" for i in range(129)]},
            {"entry_ids": ["../invalid"]},
            {"follow": True},
            {"path": str(folder)},
            {"separate": True},
        ):
            call(t, endpoint, "POST", 422, **(body | change))
        for route in ("choices", "pending"):
            call(t, API + "/" + route, "GET", 422, path="invalid")
        with writing(t.state.db) as db:
            db.get(ProjectRoot, first["id"]).owner_id = "fictional-other"
        assert len(choices(t)) == 1 and pending(t) == 1
        assert add(t, first, [first["entries"][0]["id"]], 404) == "not_found"


def test_logout_stops_before_next_member(paths, tmp_path, monkeypatch):
    folder = tmp_path / "虚构多项"
    code(folder)
    code(folder, "星盘")
    with desktop(paths) as t:
        root = pick(t, monkeypatch, folder)
        inspect = project_folder._inspect
        visited = []

        def interrupted(*args, **kwargs):
            visited.append(args[3])
            result = inspect(*args, **kwargs)
            call(t, "session", "DELETE")
            return result

        monkeypatch.setattr(project_folder, "_inspect", interrupted)
        assert add(t, root, [e["id"] for e in root["entries"]], 401) == "login_required"
        assert len(visited) == 1 and counts(t)[-1] == 0


def test_budget_recovery_and_full_128_members(paths, tmp_path, monkeypatch):
    folder = tmp_path / "虚构满额工作区"
    for i in range(128):
        code(folder, f"虚构工程{i:03}")
    with desktop(paths) as t:
        root = pick(t, monkeypatch, folder)
        ids = [e["id"] for e in root["entries"]]
        assert len(ids) == 128 and not root["automatic"]
        with monkeypatch.context() as scope:
            scope.setattr(project_folder, "MAX_SCAN_ENTRIES", 3)
            assert add(t, root, ids, 422) == "project_scan_limit"
        assert read(t) == [root] and counts(t)[-1] == 0
        reviewed = add(t, root, ids)
        assert pending(t) == 0 and counts(t) == [1, 128, 128]
        assert reviewed["version"] == root["version"] + 1
        assert all(e["state"] == "linked" for e in reviewed["entries"])
        assert all(p["state"] == "candidate" for p in call(t, "projects")["projects"])


def test_replaced_root_and_missing_item_do_not_create_candidates(paths, tmp_path, monkeypatch):
    folder = tmp_path / "虚构原位置"
    item = code(folder)
    with desktop(paths) as t:
        root = pick(t, monkeypatch, folder)
        selected = [root["entries"][0]["id"]]
        previous = item.rename(tmp_path / "移出授权")
        code(folder)
        assert add(t, root, selected, 409) == "stale_preview"
        folder.rename(tmp_path / "移动根目录")
        code(folder)
        assert add(t, root, selected, 409) == "project_root_changed"
        assert act(t, root, "refresh", 409) == "project_root_changed"
        (stale,) = choices(t)
        assert stale["entries"][0]["batch_block"] == "unavailable"
        assert add(t, stale, selected, 409) == "stale_preview"
        assert previous.exists() and counts(t)[-1] == 0
