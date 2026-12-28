"""Only temporary synthetic sources and an injected local installation list. No host scan."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import Mock, patch

import pytest
from conftest import open_client
from library_support import call, consent, launch, project, sync, write_export
from test_app_discovery import allow, sandbox, signed, turns
from test_app_profiles import ROOT, add, update, verified_progress_project

from app.core.config import OWNER
from app.core.errors import AppError
from app.models.app_profiles import AppProfile
from app.models.library import Source
from app.repositories.owned import writing
from app.schemas.app_profiles import ToolRequest
from app.services import app_profiles, scheduler
from app.tools.documents import ReadIssue

PREVIEW = ROOT + "/access/preview"
CONFIRM = ROOT + "/access/confirm"
INTERVAL = {"mode": "interval", "hours": 18}


@pytest.fixture
def client(paths):
    with signed(sandbox(paths, Mock(return_value=({"fake": "云谷笔记"}, False)))) as t:
        yield t


def intent(row, action, **options):
    return {
        "profile_id": row["id"],
        "version": row["version"],
        "operation": {"action": action, **options},
    }


def prepare(t, row, action, **options):
    data = intent(row, action, **options)
    detail = call(t, PREVIEW, "POST", **data)
    assert detail["schema_version"] == "app.access.v1"
    assert detail["profile_id"] == row["id"] and detail["version"] == row["version"]
    assert detail["name"] == row["name"] and detail["action"] == action
    assert detail["scope"] == row["scope"] and detail["purpose"] == row["purpose"]
    assert detail["schedule"] == options.get("schedule", row["schedule"])
    if "location" in options:
        assert options["location"] not in str(detail)
    return {**data, "confirm": True, "preview_id": detail["preview_id"]}


def apply(t, row, action, **options):
    result = call(t, CONFIRM, "POST", **prepare(t, row, action, **options))
    assert result["id"] == row["id"] and result["version"] > row["version"]
    return result


def test_tool_inventory_to_grant_sync_and_revoke_across_restart(paths, tmp_path):
    scan = Mock(return_value=({"fake": "云谷笔记"}, False))
    path = write_export(tmp_path / "问答.json", turns())
    with signed(sandbox(paths, scan)) as t:
        assert not call(t, "discovery")["scan_enabled"]
        assert not call(t, ROOT)
        scan.assert_not_called()
        snap = allow(t)
        row = add(t, name="云谷笔记", app="fake", discovery_version=snap["version"])
        assert not row["readable"] and not call(t, "sources")
        off = call(
            t, "discovery/scan", "PUT", **consent(snap), enabled=False, locations=snap["scan_locations"]
        )
        assert not off["scan_enabled"]
        with patch.object(scheduler, "read_bytes", side_effect=AssertionError("unexpected read")):
            request = prepare(t, row, "grant", location=str(path))
            assert call(t, ROOT) == [row] and not call(t, "sources")
            row = call(t, CONFIRM, "POST", **request)
            assert row["readable"] and not row["collecting"] and row["schedule"] == {"mode": "manual"}
            src = call(t, "sources")[0]
            launch(t, src, 409)
            row = apply(t, row, "start")
            assert row["collecting"] and not call(t, "sources")[0]["recent"]
            assert not call(t, "library")["total"]
        assert scan.call_count == 1
    with signed(sandbox(paths, scan)) as t:
        assert call(t, ROOT) == [row] and scan.call_count == 1
        src = call(t, "sources")[0]
        assert src["id"] == row["source_id"] and src["version"] == row["source_version"]
        assert not src["automatic"] and not src["next_collection_at"]
        assert sync(t, src)["added"] == 1 and call(t, "library")["total"] == 1
        paused = apply(t, row, "pause")
        assert paused["readable"] and not paused["collecting"]
        launch(t, src, 409)
        launch(t, call(t, "sources")[0], 409)
        new = apply(t, paused, "start")
        src = call(t, "sources")[0]
        with patch.object(t.state.scheduler, "dispatch"):
            job = launch(t, src)
        path.unlink()  # Missing or moved files must never prevent the owner from revoking.
        revoked = apply(t, new, "revoke")
        assert not revoked["readable"] and not revoked["collecting"]
        assert call(t, "sync-runs/" + job["id"])["state"] == "paused"
    with signed(sandbox(paths, scan)) as t:
        assert scan.call_count == 1
        assert call(t, ROOT) == [revoked] and call(t, "library")["total"] == 1
        dead = call(t, "sources")[0]
        assert dead["profile_access"] == "revoked" and not dead["enabled"]
        for r in (src, dead):
            launch(t, r, 409)
            call(t, "sources/" + r["id"], "PATCH", 409, **consent(r), enabled=True)
        call(t, PREVIEW, "POST", 409, **intent(revoked, "start"))


def test_exact_file_owner_and_confirm_binding(client, tmp_path):
    t = client
    row, other = add(t), add(t, name="松针")
    left, right = [tmp_path / name for name in ("甲", "乙")]
    for folder in (left, right):
        folder.mkdir()
        write_export(folder / "记录.json", turns())
    location = str(left / "记录.json")
    req = prepare(t, row, "grant", location=location)
    with t.state.db() as db, pytest.raises(AppError) as err:
        app_profiles.preview_access(
            db, "someone-else", ToolRequest(**intent(row, "grant", location=location))
        )
    assert err.value.status == 404
    for val in (False, 1, "true", None):
        call(t, CONFIRM, "POST", 422, **{**req, "confirm": val})
    for change in (
        {"preview_id": "1" * 64},
        {"profile_id": other["id"]},
        {"operation": {"action": "grant", "location": str(right / "记录.json")}},
        {"version": row["version"] + 1},
    ):
        call(t, CONFIRM, "POST", 409, **{**req, **change})
    assert not call(t, "sources")
    with ThreadPoolExecutor(2) as pool:
        results = list(
            pool.map(lambda _: t.client.post("/api/v1/" + CONFIRM, json=req).status_code, range(2))
        )
    assert sorted(results) == [200, 409]
    assert len(call(t, "sources")) == 1 and not call(t, "library")["total"]
    call(t, CONFIRM, "POST", 409, **req)


@pytest.mark.parametrize(
    "operation",
    [
        {"action": "exec", "command": "placeholder"},
        {"action": "start", "location": "/"},
        {"action": "grant", "location": "/", "enabled": True},
        {"action": "grant", "location": " /"},
        {"action": "grant", "location": "/", "project_id": "1" * 32},
        {"action": "schedule", "schedule": {"mode": "interval", "hours": 0}},
        {"action": "schedule", "schedule": {"mode": "fixed", "days": [2, 2], "times": ["11:00"]}},
        {"action": "revoke", "project_version": 5},
        {"action": "pause", "automatic": False},
    ],
)
def test_no_generic_actions_no_mixed_grants(client, operation):
    data = {**intent(add(client), "start"), "operation": operation}
    call(client, PREVIEW, "POST", 422, **data)
    assert not call(client, "sources")


def test_preview_rejects_ineligible_location_and_rechecks_after_change(client, tmp_path):
    row = add(client)
    file = write_export(tmp_path / "记录.json", turns())
    other = tmp_path / "记录.md"
    other.write_text("虚构报告")
    for value in ("/", "https://example.invalid/a.json", str(other), str(tmp_path)):
        call(client, PREVIEW, "POST", 422, **intent(row, "grant", location=value))
    req = prepare(client, row, "grant", location=str(file))
    file.unlink()
    file.symlink_to(other)
    call(client, CONFIRM, "POST", 422, **req)
    assert not call(client, "sources")


def test_report_schedule_is_a_separate_decision(client, tmp_path):
    t = client
    inbox = tmp_path / "报告"
    inbox.mkdir()
    (inbox / "演示.md").write_text("这是独立临时目录中的虚构验证文件。")
    row = add(t, purpose="reports")
    row = apply(t, row, "grant", location=str(inbox))
    old = prepare(t, row, "start")
    req = prepare(t, row, "schedule", schedule=INTERVAL)
    altered = intent(row, "schedule", schedule={"mode": "interval", "hours": 1})
    call(t, CONFIRM, "POST", 409, **{**req, **altered})
    row = call(t, CONFIRM, "POST", **req)
    assert not row["collecting"] and not call(t, "sources")[0]["next_collection_at"]
    call(t, CONFIRM, "POST", 409, **old)
    row = apply(t, row, "start")
    src = call(t, "sources")[0]
    assert src["automatic"] and src["next_collection_at"] and not src["recent"]
    row = apply(t, row, "schedule", schedule={"mode": "manual"})
    src = call(t, "sources")[0]
    assert not src["automatic"] and not src["next_collection_at"]
    assert sync(t, src)["added"] == 1
    assert not apply(t, row, "revoke")["readable"]


def test_progress_needs_the_exact_followed_project(client, tmp_path):
    p = verified_progress_project(client, tmp_path)
    candidate = project(client, name="未跟进", follow=False)
    path = tmp_path / "虚构进度.md"
    path.write_text("项目名称：项目甲\n阶段：内部校对\n截止日期：2027-01-31")
    row = add(client, purpose="progress")
    base = {"location": str(path)}
    call(client, PREVIEW, "POST", 422, **intent(row, "grant", **base))
    for target, revision in ((candidate, candidate["version"]), (p, p["version"] + 1)):
        call(
            client,
            PREVIEW,
            "POST",
            409,
            **intent(row, "grant", **base, project_id=target["id"], project_version=revision),
        )
    row = apply(client, row, "grant", **base, project_id=p["id"], project_version=p["version"])
    assert row["project_id"] == p["id"]
    row = apply(client, row, "start")
    assert sync(client, call(client, "sources")[0])["added"] == 1
    assert call(client, "projects/" + p["id"])["stage"] == p["stage"]
    assert not apply(client, row, "revoke")["readable"]


def test_disconnected_profile_cannot_queue_or_commit_despite_stale_switch(client, tmp_path):
    t = client
    file = write_export(tmp_path / "导出.json", turns())
    row = apply(t, add(t), "grant", location=str(file))
    row = apply(t, row, "start")
    src = call(t, "sources")[0]
    with patch.object(t.state.scheduler, "dispatch"):
        job = launch(t, src)
    with writing(t.state.db) as db:
        db.get(AppProfile, row["id"]).source_id = None
        assert db.get(Source, src["id"]).enabled
    with t.state.db() as db, pytest.raises(ReadIssue):
        scheduler.require_active(db, OWNER, job["id"])
    assert launch(t, src, 409)["error"]["code"] == "paused"
    assert not call(t, "library")["total"]


def test_tool_grant_needs_owner_and_local_desk(paths):
    data = intent({"id": "0" * 32, "version": 1}, "start")
    with open_client(sandbox(paths, Mock())) as c:
        assert c.post("/api/v1/" + PREVIEW, json=data).status_code == 401
    with signed(sandbox(paths, Mock(), demo=True)) as t:
        call(t, PREVIEW, "POST", 403, **data)


@pytest.mark.parametrize("stop", ["pause", "revoke", "legacy_revoke"])
def test_inflight_tool_does_not_revive_after_new_grant(client, tmp_path, monkeypatch, stop):
    """A previously saved profile and the new desk both retire jobs by the same revision."""
    t = client
    path = write_export(tmp_path / "虚构.json", turns())
    row = add(t)
    row = update(t, row, "permission", enabled=True, location=str(path))
    row = update(t, row, "collection", enabled=True)
    original = call(t, "sources")[0]
    waiting, release = Event(), Event()
    worker = scheduler.Collector.run
    pair = scheduler.pair
    finished = Event()

    def track(self):
        try:
            worker(self)
        finally:
            finished.set()

    def hold(*args, **kwargs):
        result = pair(*args, **kwargs)
        waiting.set()
        assert release.wait(8)
        return result

    with monkeypatch.context() as m:
        m.setattr(scheduler.Collector, "run", track)
        m.setattr(scheduler, "pair", hold)
        task = launch(t, original)
        try:
            assert waiting.wait(5)
            stale = prepare(t, row, "schedule", schedule=INTERVAL)
            if stop == "legacy_revoke":
                call(t, "sources/" + original["id"], "PATCH", **consent(original), enabled=False)
                row = call(t, ROOT)[0]
            else:
                row = apply(t, row, stop)
            call(t, CONFIRM, "POST", 409, **stale)
            assert not row["collecting"]
            allowed = call(t, "reading/space/permissions")
            key = "source." + original["id"]
            assert any(r["key"] == key for r in allowed["allowed"]) == (stop == "pause")
            if stop != "pause":
                assert any(r["key"] == "profile." + row["id"] for r in allowed["blocked"])
                row = apply(t, row, "grant", location=str(path))
            row = apply(t, row, "start")
            assert row["source_id"] == original["id"] and row["source_version"] > original["version"]
            launch(t, original, 409)
        finally:
            release.set()
        assert finished.wait(5)
    assert call(t, "sync-runs/" + task["id"])["state"] == "paused"
    assert not call(t, "library")["total"]
    assert sync(t, call(t, "sources")[0])["added"] == 1
