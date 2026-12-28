"""Discovery preferences must not double as a scan or a source grant."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import Mock

import pytest
from conftest import open_client
from library_support import call, consent, grant
from test_app_discovery import sandbox, signed
from test_scan_permission import permit

from app.core.config import OWNER
from app.models.library import AppDiscovery

ROUTE = "discovery/locations"


def save(t, previous, locations, status=200):
    return call(t, ROUTE, "PUT", status, locations=locations, **consent(previous))


def test_choose_while_off_and_restart_never_scans(paths):
    scan = Mock(return_value=({"kimi": "Kimi"}, False))
    with signed(sandbox(paths, scan)) as t:
        fresh = call(t, "discovery")
        assert not fresh["scan_enabled"] and not fresh["scan_locations"]
        permit(t, fresh["version"], ["personal"], enabled=False, status=422)
        row = save(t, fresh, ["commands", "personal"])
        assert row == fresh | {"scan_locations": ["personal", "commands"], "version": 2}
        assert save(t, row, ["personal", "commands"]) == row
        assert save(t, fresh, ["system"], 409)["error"]["code"] == "stale_version"
        permit(t, fresh["version"], ["system"], status=409)
        assert call(t, "workspace")["discovery_prompt"] == row["version"]
        call(t, "discovery/rescan", "POST", 409, **consent(row))
    with signed(sandbox(paths, scan)) as t:
        assert call(t, "discovery") == row
        assert not call(t, "sources")
        scan.assert_not_called()
        enabled = permit(t, row["version"], row["scan_locations"])
        assert enabled["scan_enabled"] and len(enabled["apps"]) == 1
        assert save(t, enabled, ["system"], 409)["error"]["code"] == "scan_enabled"
        assert call(t, "discovery") == enabled
        scan.assert_called_once_with(("personal", "commands"))
        assert permit(t, enabled["version"], ["system"])["scan_locations"] == ["system"]
        assert scan.call_count == 2


def test_new_scope_retires_old_inventory_only_without_revoking_grants(paths, tmp_path):
    scan = Mock(return_value=({"codex": "Codex"}, True))
    with signed(sandbox(paths, scan)) as t:
        reports = tmp_path / "inbox"
        reports.mkdir()
        existing = grant(t, "reports", path=reports)
        initial = permit(t, 1, ["system"])
        assert initial["apps"] and initial["scanned_at"] and initial["partial"]
        stopped = permit(t, initial["version"], ["system"], enabled=False)
        assert save(t, stopped, ["system"]) == stopped
        saved = save(t, stopped, ["personal"])
        assert not saved["apps"] and not saved["scanned_at"] and not saved["partial"]
        assert not saved["scan_enabled"] and saved["dismissed"]
        assert saved["scan_locations"] == ["personal"]
        choice = dict(app="codex", mode="native", schedule={"mode": "manual"})
        for snapshot, status in ((stopped, 409), (saved, 422)):
            call(t, "discovery/connect", "POST", status, choices=[choice], **consent(snapshot))
        assert call(t, "sources") == [existing]
    with signed(sandbox(paths, scan)) as t:
        assert call(t, "discovery") == saved
        assert "discovery_count" not in call(t, "workspace")
        assert call(t, "sources") == [existing]
    scan.assert_called_once_with(("system",))


def test_repair_invalid_legacy_locations_never_reactivates_a_scan(paths):
    scan = Mock(return_value=({}, False))
    with signed(sandbox(paths, scan)) as t:
        with t.state.db.begin() as db:
            row = db.get(AppDiscovery, OWNER)
            row.scan_enabled, row.scan_locations = True, ["unknown"]
        invalid = call(t, "discovery")
        assert not invalid["scan_enabled"]
        permissions = call(t, "reading/space/permissions")
        assert "discovery" in {item["key"] for item in permissions["blocked"]}
        assert "discovery" not in {item["key"] for item in permissions["allowed"]}
        repaired = save(t, invalid, ["personal"])
        assert not repaired["scan_enabled"]
    with signed(sandbox(paths, scan)) as t:
        assert call(t, "discovery") == repaired
        scan.assert_not_called()


def test_simultaneous_edits_cannot_overwrite_each_other(paths):
    scan = Mock(return_value=({}, False))
    with signed(sandbox(paths, scan)) as t:
        barrier = Barrier(2)

        def attempt(key):
            barrier.wait(timeout=5)
            return t.client.put("/api/v1/" + ROUTE, json=dict(confirm=True, version=1, locations=[key]))

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(attempt, ["personal", "system"]))
        assert sorted(r.status_code for r in results) == [200, 409]
        assert call(t, "discovery") == next(r.json() for r in results if r.status_code == 200)
        scan.assert_not_called()


def test_disabled_feature_demo_and_anonymous_requests_cannot_save(paths):
    body = dict(confirm=True, version=1, locations=["system"])
    scan = Mock(return_value=({}, False))
    with open_client(sandbox(paths, scan)) as client:
        assert client.put("/api/v1/" + ROUTE, json=body).status_code == 401
    with signed(sandbox(paths, None)) as t:
        assert call(t, ROUTE, "PUT", 403, **body)["error"]["code"] == "discovery_disabled"
    with signed(sandbox(paths, scan, demo=True)) as t:
        assert call(t, ROUTE, "PUT", 403, **body)["error"]["code"] == "demo_only"
    scan.assert_not_called()


@pytest.mark.parametrize(
    "changes",
    [
        {"locations": []},
        {"locations": ["system", "system"]},
        {"locations": ["system", "personal", "commands", "system"]},
        {"locations": ["system", "unknown"]},
        {"locations": "personal"},
        {"locations": [True]},
        {"confirm": False},
        {"confirm": 1},
        {"version": True},
        {"enabled": True},
        {"enabled": False},
        {"app": "orca"},
    ],
)
def test_no_implied_permissions_or_untrusted_locations(paths, changes):
    scan = Mock(return_value=({}, False))
    with signed(sandbox(paths, scan)) as t:
        before = call(t, "discovery")
        data = dict(confirm=True, version=1, locations=["commands"])
        call(t, ROUTE, "PUT", 422, **(data | changes))
        assert call(t, "discovery") == before and not call(t, "sources")
        scan.assert_not_called()
