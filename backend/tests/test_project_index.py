"""Desktop HTTP boundary. Real local metadata and SQLite, fake picker/clock/credentials."""

import shutil
import sqlite3

import pytest
from conftest import sign_in
from library_support import call, consent, project
from sqlalchemy import func, select
from test_project_folder import desktop, follow

from app.models.project_index import ProjectBinding, ProjectRoot, ProjectSighting
from app.repositories.owned import writing
from app.services.project_index import INTERVAL
from app.tools import project_folder

API = "reading/project-index"


def code(root, name="风筝", relative="engine/forecast.py"):
    filename = root / name / relative
    filename.parent.mkdir(exist_ok=True, parents=True)
    filename.write_text("print('fictional source not to be read')")
    return root / name


def pick(t, monkeypatch, folder, *, automatic=False, status=200):
    # Same-clock enrollments are ordered by opaque id, not by insertion.
    known = {r["id"] for r in read(t)} if status == 200 else set()
    monkeypatch.setattr(project_folder, "select_root", lambda: str(folder))
    res = call(t, API + "/choose", "POST", status, automatic=automatic, confirm=True)
    if status == 200:
        assert "forecast.py" not in str(res) and "fictional source" not in str(res)
        assert str(folder) not in str(res)
        (added,) = [r for r in res["roots"] if r["id"] not in known]
        assert {r["id"] for r in res["roots"]} == known | {added["id"]}
        return added
    return res["error"]["code"]


def read(t):
    return call(t, API)["roots"]


def act(t, root, route, status=200, **kw):
    res = call(t, API + "/" + root["id"] + "/" + route, "POST", status, **consent(root), **kw)
    if status != 200:
        return res["error"]["code"]
    return next((r for r in res["roots"] if r["id"] == root["id"]), None)


def decide(t, root, name, action, status=200, **kwargs):
    item = next(e for e in root["entries"] if e["name"] == name)
    return act(t, root, "review", status, entry_id=item["id"], action=action, **kwargs)


def counts(t):
    with t.state.db() as db:
        return [
            db.scalar(select(func.count()).select_from(model))
            for model in (ProjectRoot, ProjectSighting, ProjectBinding)
        ]


def test_product_not_conversation_and_confirm_separately(paths, tmp_path, monkeypatch):
    folder = tmp_path / "虚构产品工作区"
    product = code(folder / "projects")
    code(folder / "projects", "单文件", "fix.sh")
    code(folder / "projects", "有文档", "PRD.md")
    code(folder / "projects", "联调备份", "node_modules/vue/index.js")
    code(folder / "projects", "输出", "dist/bundle.js")
    (folder / "setup-workspace.sh").write_text("echo hello")
    with desktop(paths) as t:
        assert read(t) == []
        root = pick(t, monkeypatch, folder)
        assert root["version"] == 1 and not root["automatic"] and not root["issue"]
        assert [(e["name"], e["strength"], e["state"]) for e in root["entries"]] == [
            ("风筝", "strong", "pending"),
            ("单文件", "weak", "pending"),
        ]
        assert call(t, "reading/projects")["projects"] == []
        assert not call(t, "sources")
        assert pick(t, monkeypatch, folder, status=409) == "project_duplicate"
        assert pick(t, monkeypatch, product, status=409) == "project_duplicate"
        fresh = decide(t, root, "风筝", "add")
        assert fresh["version"] == 2
        assert decide(t, root, "单文件", "add", 409) == "stale_version"
        (p,) = call(t, "reading/projects")["projects"]
        assert p["state"] == "candidate" and not p["following"] and not p["recorded_status"]
        assert p["folder_check"]["state"] == "verified"
        assert not p["stage"] and not p["due"] and not p["next_step"]
        checked = follow(t, p)["project"]
        assert checked["following"] and not checked["recorded_status"]
        assert counts(t) == [1, 2, 1]
        assert not t.state.accounts.calls
        monkeypatch.setattr(project_folder, "select_folder", lambda: str(product))
        rejected = call(
            t,
            "projects",
            "POST",
            409,
            confirm=True,
            name="同一工程第二个名字",
            follow=True,
            verify_folder=True,
        )
        assert rejected["error"]["code"] == "project_duplicate"
        assert [checked] == call(t, "reading/projects")["projects"]
        assert decide(t, fresh, "风筝", "add", 409) == "project_duplicate"
        assert act(t, fresh, "revoke") is None
        assert read(t) == [] and counts(t) == [0, 0, 1]
        assert [checked] == call(t, "reading/projects")["projects"]
        # No hidden access. Fresh native consent can rediscover the existing project.
        new_root = pick(t, monkeypatch, folder)
        by_name = {e["name"]: e for e in new_root["entries"]}
        assert by_name["风筝"]["project_id"] == checked["id"]


def test_missing_moves_and_late_replacement_cannot_inherit_decision(paths, tmp_path, monkeypatch):
    folder = tmp_path / "作品"
    old = code(folder)
    with desktop(paths) as t:
        root = pick(t, monkeypatch, folder)
        entry = root["entries"][0]
        ignored = decide(t, root, "风筝", "ignore")
        moved = old.rename(folder / "风筝新名")
        updated = act(t, ignored, "refresh")
        assert updated["entries"][0]["id"] == entry["id"]
        assert updated["entries"][0]["state"] == "ignored"
        restored = decide(t, updated, "风筝新名", "restore")
        assert restored["entries"][0]["state"] == "pending"
        # Metadata changed while viewing a proposal.
        code(folder, "风筝新名", "src/extra.ts")
        assert decide(t, restored, "风筝新名", "add", 409) == "stale_preview"
        bound = decide(t, act(t, restored, "refresh"), "风筝新名", "add")
        pid = bound["entries"][0]["project_id"]
        moved.rename(tmp_path / "移出")
        code(folder, "风筝新名")
        later = act(t, bound, "refresh")
        new, missing = later["entries"]
        assert missing["state"] == "missing" and missing["project_id"] == pid
        assert new["state"] == "pending" and new["possible_ids"] == [pid]
        assert new["id"] != entry["id"] and not new["project_id"]
        assert len(call(t, "projects")["projects"]) == 1


def test_weak_separate_review_cannot_become_active_on_first_pick(paths, tmp_path, monkeypatch):
    folder = tmp_path / "本机工具"
    weak = code(folder, "图片工具", "fix.sh")
    with desktop(paths) as t:
        monkeypatch.setattr(project_folder, "select_folder", lambda: str(weak))
        err = call(
            t, "projects", "POST", 409, confirm=True, follow=True, verify_folder=True, name="临时脚本"
        )
        assert err["error"]["code"] == "project_weak" and not call(t, "projects")["projects"]
        root = pick(t, monkeypatch, folder)
        assert root["entries"][0]["strength"] == "weak"
        assert decide(t, root, "图片工具", "add", 409) == "project_weak"
        assert not call(t, "projects")["projects"]
        decide(t, root, "图片工具", "add", weak_confirmed=True)
        (p,) = call(t, "reading/projects")["projects"]
        assert p["state"] == "candidate" and not p["following"]
        assert follow(t, p)["project"]["following"]


def test_bind_to_existing_and_confirm_distinct_copy(paths, tmp_path, monkeypatch):
    folder = tmp_path / "多项目"
    original = code(folder)
    code(folder, relative="src/flight.swift")
    shutil.copytree(original, folder / "新产品")
    with desktop(paths) as t:
        p = project(t, "风筝", follow=False, stage="小范围试用", due="2027-01-06")
        root = pick(t, monkeypatch, folder)
        assert decide(t, root, "风筝", "add", 409) == "project_duplicate"
        assert (
            decide(t, root, "风筝", "bind", 409, project_id=p["id"], project_version=3)
            == "stale_version"
        )
        bound = decide(t, root, "风筝", "bind", project_id=p["id"], project_version=p["version"])
        current = call(t, "projects/" + p["id"])
        assert current["stage"] == p["stage"] and current["due"] == p["due"]
        assert current["events"][1:] == p["events"] and not current["bucket"]
        copy = next(e for e in bound["entries"] if e["name"] == "新产品")
        assert copy["possible_ids"] == [p["id"]]
        assert decide(t, bound, "新产品", "add", 409) == "project_duplicate"
        assert (
            decide(
                t, bound, "新产品", "bind", 409, project_id=p["id"], project_version=current["version"]
            )
            == "project_bound"
        )
        separate = decide(t, bound, "新产品", "add", separate=True)
        assert len({e["project_id"] for e in separate["entries"]}) == 2
        assert counts(t) == [1, 2, 2]
        assert not any(i["following"] for i in call(t, "reading/projects")["projects"])


def test_scheduled_rechecks_survive_restart_pause_and_revoke(paths, tmp_path, monkeypatch):
    now = 1_798_411_200_000
    folder = tmp_path / "开发产品"
    code(folder)
    with desktop(paths, clock=lambda: now) as t:
        root = pick(t, monkeypatch, folder, automatic=True)
        ignored = decide(t, root, "风筝", "ignore")
        assert t.state.scheduler.projects_due
        assert not t.state.accounts.calls
    code(folder, "地图")
    monkeypatch.setattr(project_folder, "select_root", lambda: pytest.fail("unexpected dialog"))
    with desktop(paths, clock=lambda: now) as t:

        def tick():
            t.state.scheduler.projects_due(t.state.scheduler.stop)

        now += INTERVAL - 1
        tick()
        assert read(t) == [ignored]
        now += 1
        tick()
        (current,) = read(t)
        assert current["checked_at"] == now
        assert [(e["name"], e["state"]) for e in current["entries"]] == [
            ("地图", "pending"),
            ("风筝", "ignored"),
        ]
        tick()
        assert [current] == read(t)
        assert not call(t, "projects")["projects"]
        paused = act(t, current, "schedule", automatic=False)
        code(folder, "摘星")
        now += 2 * INTERVAL
        tick()
        assert read(t) == [paused]
        assert len(act(t, paused, "refresh")["entries"]) == 3
        enabled = act(t, read(t)[0], "schedule", automatic=True)
        act(t, enabled, "revoke")
        now += INTERVAL
        monkeypatch.setattr(project_folder, "scan_root", lambda *_: pytest.fail("rescan after revoke"))
        tick()
        assert counts(t) == [0, 0, 0]
    with desktop(paths, clock=lambda: now) as t:
        assert read(t) == []
        t.state.scheduler.projects_due(t.state.scheduler.stop)


def test_late_refresh_cannot_undo_revoke(paths, tmp_path, monkeypatch):
    folder = tmp_path / "产品"
    code(folder)
    with desktop(paths) as t:
        root = pick(t, monkeypatch, folder, automatic=True)
        original = project_folder.scan_root

        def during(*args):
            result = original(*args)
            assert args[-1]()
            act(t, root, "revoke")
            assert not args[-1]()
            return result

        monkeypatch.setattr(project_folder, "scan_root", during)
        assert act(t, root, "refresh", 404) == "not_found"
        assert read(t) == [] and counts(t) == [0, 0, 0]


def test_no_grant_on_cancel_invalid_request_or_logout(paths, tmp_path, monkeypatch):
    folder = tmp_path / "产品"
    code(folder)
    monkeypatch.setattr(project_folder, "select_root", lambda: pytest.fail("picker must not open"))
    with desktop(paths) as t:
        for body in [
            dict(confirm=True, automatic=True, location=str(folder)),
            dict(confirm=1, automatic=True),
            dict(confirm=True, automatic=1),
            dict(confirm=False, automatic=False),
            dict(confirm=True),
        ]:
            call(t, API + "/choose", "POST", 422, **body)
        call(t, API, "GET", 422, path="unsafe")

        def logout():
            call(t, "session", "DELETE")
            return str(folder)

        monkeypatch.setattr(project_folder, "select_root", logout)
        monkeypatch.setattr(project_folder, "scan_root", lambda *_: pytest.fail("scan post logout"))
        call(t, API + "/choose", "POST", 401, confirm=True, automatic=True)
        sign_in(t.client)
        assert not read(t) and counts(t) == [0, 0, 0]


def test_wrong_owner_cannot_list_or_modify_another_index(paths, tmp_path, monkeypatch):
    folder = tmp_path / "产品"
    code(folder)
    with desktop(paths) as t:
        root = pick(t, monkeypatch, folder)
        with writing(t.state.db) as db:
            db.get(ProjectRoot, root["id"]).owner_id = "fictional-other"
            db.get(ProjectSighting, root["entries"][0]["id"]).owner_id = "fictional-other"
        assert not read(t)
        monkeypatch.setattr(
            project_folder, "scan_root", lambda *_: pytest.fail("another owner's folder")
        )
        for action in ("refresh", "revoke"):
            assert act(t, root, action, 404) == "not_found"
        assert decide(t, root, "风筝", "add", 404) == "not_found"
        assert counts(t) == [1, 1, 0]


def test_root_replacement_disables_scheduled_access_and_fails_closed(paths, tmp_path, monkeypatch):
    folder = tmp_path / "虚构项目库"
    code(folder)
    with desktop(paths) as t:
        root = pick(t, monkeypatch, folder, automatic=True)
        folder.rename(tmp_path / "原项目库")
        code(folder, "不在授权内")
        assert act(t, root, "refresh", 409) == "project_root_changed"
        (changed,) = read(t)
        assert changed["issue"] and not changed["automatic"] and changed["entries"] == root["entries"]
        assert "不在授权内" not in str(changed)
        assert act(t, changed, "schedule", 409, automatic=True) == "project_root_changed"
        assert decide(t, changed, "风筝", "add", 409) == "project_root_changed"
        assert not call(t, "projects")["projects"]


def test_scan_limit_does_not_replace_known_good_snapshot(paths, tmp_path, monkeypatch):
    folder = tmp_path / "虚构产品"
    code(folder)
    with desktop(paths) as t:
        root = pick(t, monkeypatch, folder)
        code(folder, "新项目")
        with monkeypatch.context() as scope:
            scope.setattr(project_folder, "MAX_SCAN_ENTRIES", 1)
            assert act(t, root, "refresh", 422) == "project_scan_limit"
        (failed,) = read(t)
        assert failed["entries"] == root["entries"] and failed["checked_at"] == root["checked_at"]
        assert failed["issue"]
        refreshed = act(t, failed, "refresh")
        assert not refreshed["issue"] and len(refreshed["entries"]) == 2


def test_upgrade_never_turns_old_evidence_into_a_grant(paths, tmp_path, monkeypatch):
    from alembic.config import Config as MigrationConfig
    from sqlalchemy import URL, create_engine
    from sqlalchemy.orm import Session

    from alembic import command
    from app.core.config import BACKEND, OWNER, Config
    from app.models.library import Project
    from app.services.projects import event, manual_evidence

    Config(paths)
    path = paths.data / "shizhi.sqlite3"
    engine = create_engine(URL.create("sqlite", database=str(path)))
    cfg = MigrationConfig()
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "0026_skill_authoring")
        with Session(bind=conn) as db:
            project_row = Project(
                name="风筝",
                state="active",
                stage="已确认阶段",
                next_step="等待反馈",
                owner_id=OWNER,
                due="2027-01-12",
            )
            db.add(project_row)
            db.flush()
            key = project_row.id
            event(db, project_row, "folder_verified", None, manual_evidence())
            db.commit()
    engine.dispose()
    with sqlite3.connect(path) as db:
        before = [
            db.execute(f"select * from {name}").fetchall() for name in ("projects", "project_events")
        ]
    with desktop(paths) as t:
        assert not read(t) and counts(t) == [0, 0, 0]
        p = call(t, "projects/" + key)
        assert p["folder_check"]["state"] == "legacy" and p["state"] == "active"
        with sqlite3.connect(path) as db:
            assert db.execute("pragma foreign_key_check").fetchall() == []
            assert db.execute("pragma integrity_check").fetchone() == ("ok",)
            assert before == [
                db.execute(f"select * from {name}").fetchall()
                for name in ("projects", "project_events")
            ]
        folder = tmp_path / "虚构工作区"
        code(folder)
        root = pick(t, monkeypatch, folder)
        assert root["entries"][0]["possible_ids"] == [key]
        decide(t, root, "风筝", "bind", project_id=key, project_version=p["version"])
    with desktop(paths) as t:
        restored = call(t, "projects/" + key)
        assert restored["folder_check"]["state"] == "verified"
        for name in (
            "state",
            "name",
            "stage",
            "due",
            "next_step",
            "risk",
            "provenance",
            "created_at",
            "linked",
        ):
            assert restored[name] == p[name]
        assert restored["events"][1:] == p["events"]


def test_stale_member_or_session_cannot_publish_an_observation(paths, tmp_path, monkeypatch):
    folder = tmp_path / "隔离仓"
    code(folder)
    with desktop(paths) as t:
        root = pick(t, monkeypatch, folder)
        inspect = project_folder.inspect_member

        def sign_out_after_read(*args):
            result = inspect(*args)
            call(t, "session", "DELETE")
            return result

        monkeypatch.setattr(project_folder, "inspect_member", sign_out_after_read)
        assert decide(t, root, "风筝", "add", 401) == "login_required"
        sign_in(t.client)
        assert read(t) == [root] and not call(t, "projects")["projects"]
        assert counts(t) == [1, 1, 0]


def test_authorized_export_cannot_duplicate_a_known_local_project(paths, tmp_path, monkeypatch):
    from library_support import grant, sync, write_export
    from test_project_recognition import manifest

    folder = tmp_path / "作品"
    code(folder)
    with desktop(paths) as t:
        root = pick(t, monkeypatch, folder)
        decide(t, root, "风筝", "add")
        original = call(t, "projects")
        for i, kind in enumerate(("orca_export", "grok_export")):
            export = write_export(tmp_path / f"input{i}.json", [], inventory=[manifest("风筝")])
            sync(t, grant(t, kind, export))
            assert call(t, "projects") == original


def test_evidence_does_not_write_progress_or_a_personal_status(paths, tmp_path, monkeypatch):
    folder = tmp_path / "工作区"
    code(folder)
    with desktop(paths) as t:
        root = pick(t, monkeypatch, folder)
        root = decide(t, root, "风筝", "add")
        (p,) = call(t, "reading/projects")["projects"]
        p = follow(t, p)["project"]
        before = call(t, "projects/" + p["id"])
        code(folder, relative="backend/app.py")
        fresh = act(t, root, "refresh")
        assert fresh["entries"][0]["source_count"] == 2
        assert fresh["entries"][0]["project_id"] == p["id"]
        assert before == call(t, "projects/" + p["id"])
        assert [p] == call(t, "reading/projects")["projects"]
        assert call(t, "sources") == []


def test_partial_overlap_only_skips_existing_directory(paths, tmp_path, monkeypatch):
    parent = tmp_path / "作品"
    first = code(parent)
    code(parent, "地图")
    with desktop(paths) as t:
        original = pick(t, monkeypatch, first)
        extra = pick(t, monkeypatch, parent)
        assert extra["overlap"] and not extra["issue"]
        assert [i["name"] for i in extra["entries"]] == ["地图"]
        only = decide(t, extra, "地图", "add")
        assert only["entries"][0]["state"] == "linked"
        assert original["entries"][0]["name"] == "风筝"
        act(t, original, "revoke")
        merged = act(t, only, "refresh")
        assert not merged["overlap"] and len(merged["entries"]) == 2
        assert len(call(t, "projects")["projects"]) == 1
