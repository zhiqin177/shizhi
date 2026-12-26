"""A durable switch controls only the installation groups confirmed by the owner."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from unittest.mock import Mock

import pytest
from conftest import open_client
from library_support import call, consent, launch, sync, wait, write_export
from test_app_discovery import MENU, choice, connect, sandbox, signed, turns

from app.core.config import OWNER
from app.core.errors import AppError
from app.models.library import AppDiscovery, Source
from app.schemas.library import ScanPermission
from app.services import scheduler
from app.services.discovery import configure
from app.tools import histories, installed


def test_initial_notice_does_not_scan_and_skip_is_durable(paths):
    scan = Mock(return_value=(MENU, False))
    with open_client(sandbox(paths, scan)) as client:
        assert (
            client.put(
                "/api/v1/discovery/scan",
                json=dict(version=1, enabled=True, locations=["personal"], confirm=True),
            ).status_code
            == 401
        )
    with signed(sandbox(paths, scan)) as t:
        for _ in range(3):
            ws = call(t, "workspace")
            assert ws["discovery_prompt"] == 1 and "discovery_count" not in ws
            snap = call(t, "discovery")
            assert not snap["apps"] and not snap["scanned_at"] and not snap["dismissed"]
        assert (
            call(t, "discovery/rescan", "POST", 409, confirm=True, version=1)["error"]["code"]
            == "scan_consent_required"
        )
        connect(t, "orca", version=1, status=422)
        assert not call(t, "sources")
        skipped = call(t, "discovery", "PATCH", version=1, confirm=True)
        assert skipped["version"] == 2 and skipped["dismissed"] and skipped["scanned_at"] == 0
        call(
            t,
            "discovery/scan",
            "PUT",
            409,
            version=1,
            enabled=True,
            locations=["personal"],
            confirm=True,
        )
        assert not scan.called
    with signed(sandbox(paths, scan)) as t:
        assert "discovery_prompt" not in call(t, "workspace")
        assert call(t, "discovery") == skipped
        assert not scan.called
        found = call(
            t, "discovery/scan", "PUT", confirm=True, version=2, enabled=True, locations=["personal"]
        )
        assert found["version"] == 3 and len(found["apps"]) == len(MENU) and found["scanned_at"] > 0
        assert not call(t, "sources") and not call(t, "library")["total"]
        call(t, "discovery/rescan", "POST", 409, version=2, confirm=True)
    with signed(sandbox(paths, scan)) as t:
        restarted = call(t, "discovery")
        assert (
            restarted["version"] == 4
            and restarted["scan_enabled"]
            and restarted["apps"] == found["apps"]
        )
        assert not call(t, "sources")
    assert len(scan.call_args_list) == 2 and all(
        c.args == (("personal",),) for c in scan.call_args_list
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"scope": None},
        {"scope": "all"},
        {"scope": True},
        {"locations": []},
        {"locations": None},
        {"locations": ["commands", "commands"]},
        {"locations": ["system", "~/Downloads"]},
        {"locations": ["all"]},
        {"locations": [True]},
        {"locations": "system"},
        {"enabled": 1},
        {"enabled": "true"},
        {"enabled": None},
        {"confirm": 1},
        {"confirm": "true"},
        {"confirm": False},
        {"version": True},
        {"folder": "/"},
        {"capture_chats": True},
    ],
)
def test_malformed_consent_never_opens_installation_locations(paths, changes):
    scan = Mock(return_value=({}, False))
    with signed(sandbox(paths, scan)) as t:
        body = dict(confirm=True, enabled=True, locations=["system"], version=1)
        call(t, "discovery/scan", "PUT", 422, **(body | changes))
        assert not scan.called and call(t, "workspace")["discovery_prompt"] == 1


def test_can_add_an_explicit_file_without_scanning_any_installations(paths, tmp_path):
    scan = Mock(return_value=(MENU, False))
    file = write_export(tmp_path / "指定导出.json", turns())
    with signed(sandbox(paths, scan)) as t:
        item = connect(t, choice(file, "other", name="指定工具"), version=1, automatic=False)[
            "sources"
        ][0]
        assert wait(t, item["recent"])["state"] == "done"
        assert call(t, "library")["total"] == 1
        assert not call(t, "discovery")["scanned_at"] and "discovery_prompt" not in call(t, "workspace")
    with signed(sandbox(paths, scan)) as t:
        assert len(call(t, "sources")) == 1
        assert not call(t, "discovery")["apps"]
        assert not scan.called


def test_concurrent_scan_clicks_share_a_single_valid_version(paths):
    scan = Mock(return_value=({}, False))
    barrier = Barrier(2)
    with signed(sandbox(paths, scan)) as t:

        def attempt():
            barrier.wait(timeout=5)
            try:
                return configure(
                    t.state,
                    OWNER,
                    ScanPermission(version=1, confirm=True, enabled=True, locations=["commands"]),
                ).version
            except AppError as error:
                return error.code

        with ThreadPoolExecutor(max_workers=2) as workers:
            calls = [workers.submit(attempt) for _ in range(2)]
            assert {c.result(timeout=8) for c in calls} == {2, "stale_version"}
        assert call(t, "workspace")["discovery_count"] == 0 and call(t, "discovery")["scanned_at"] > 0
    scan.assert_called_once_with(("commands",))


def permit(t, version, locations, enabled=True, status=200):
    return call(
        t,
        "discovery/scan",
        "PUT",
        status,
        version=version,
        enabled=enabled,
        locations=locations,
        confirm=True,
    )


def test_change_scope_stop_and_reopen_preserve_inventory_without_expanding(paths):
    scan = Mock(return_value=(MENU, False))
    with signed(sandbox(paths, scan)) as t:
        row = call(t, "discovery")
        assert not row["scan_enabled"] and not row["scan_locations"]
        permit(t, 1, ["commands"], False, 422)
        row = permit(t, 1, ["commands", "personal"])
        assert row["scan_locations"] == ["personal", "commands"]
        assert permit(t, 2, ["personal", "commands"]) == row
        assert scan.call_count == 1
        row = permit(t, 2, ["system"])
        assert len(scan.call_args_list) == 2
        for _ in range(3):
            assert call(t, "discovery") == row
            call(t, "workspace")
        call(t, "discovery/rescan", "POST", 422, version=3, confirm=True, locations=["commands"])
        call(t, "discovery/rescan", "POST", version=3, confirm=True)
        assert [c.args[0] for c in scan.call_args_list] == [
            ("personal", "commands"),
            ("system",),
            ("system",),
        ]
        off = permit(t, 4, ["system"], False)
        assert off["apps"] == row["apps"] and not off["scan_enabled"] and off["dismissed"]
        call(t, "discovery/rescan", "POST", 409, version=5, confirm=True)
        permit(t, 4, ["system"], status=409)
    with signed(sandbox(paths, scan)) as t:
        assert not call(t, "sources") and call(t, "discovery") == off
        assert scan.call_count == 3
        permit(t, 5, ["system"])
        assert scan.call_count == 4
    with signed(sandbox(paths, scan)) as t:
        assert call(t, "discovery")["scan_enabled"] and scan.call_count == 5


def test_failed_scan_cannot_relabel_the_previous_scope_as_current(paths, monkeypatch):
    monkeypatch.setattr(histories, "location", lambda *_: pytest.fail("no history grant"))
    scan = Mock(return_value=({"codex": "Codex"}, False))
    with signed(sandbox(paths, scan)) as t:
        first = permit(t, 1, ["system", "personal"])
        assert call(t, "workspace")["discovery_count"] == 1
        scan.side_effect = PermissionError
        call(t, "discovery/rescan", "POST", 503, version=2, confirm=True)
        assert call(t, "discovery") == first
    with signed(sandbox(paths, scan)) as t:
        saved = call(t, "discovery")
        assert saved["partial"] and saved["apps"] == first["apps"]
        assert saved["scanned_at"] == first["scanned_at"]
        narrowed = permit(t, saved["version"], ["personal"])
        assert narrowed["partial"] and not narrowed["apps"]
        assert call(t, "workspace")["discovery_count"] == 0
        connect(t, "codex", status=409, version=saved["version"])
        connect(t, "codex", status=422, version=narrowed["version"])
    with signed(sandbox(paths, scan)) as t:
        saved = call(t, "discovery")
        assert saved["scan_locations"] == ["personal"] and saved["scan_enabled"]
        assert saved["partial"] and not saved["apps"]
        assert call(t, "workspace")["discovery_count"] == 0
        assert not call(t, "sources") and not call(t, "library")["total"]
        scan.side_effect = None
        scan.return_value = ({"kimi": "Kimi"}, True)
        latest = call(t, "discovery/rescan", "POST", confirm=True, version=saved["version"])
        assert [a["key"] for a in latest["apps"]] == ["kimi"]
        off = permit(t, latest["version"], ["personal"], False)
        assert off["apps"] == latest["apps"] and not off["scan_enabled"]
    assert [c.args[0] for c in scan.call_args_list] == [("system", "personal")] * 3 + [
        ("personal",)
    ] * 3


@pytest.mark.parametrize("action", ["scan_only", "pause", "resume", "manual"])
def test_file_in_flight_obeys_the_read_grant_across_scan_changes(paths, tmp_path, monkeypatch, action):
    scan = Mock(return_value=({"codex": "Codex"}, False))
    monkeypatch.setattr(histories, "location", lambda *_: pytest.fail("no history grant"))
    first = write_export(tmp_path / "甲.json", turns())
    second = write_export(tmp_path / "乙.json", turns("雾凇如何形成？", "水汽遇冷凝华。"))
    write_export(tmp_path / "未选择.json", turns())
    reads = Mock(wraps=scheduler.read_bytes)
    monkeypatch.setattr(scheduler, "read_bytes", reads)
    parsed, release = Event(), Event()
    pair = scheduler.pair

    def hold_first(*args, **kwargs):
        result = pair(*args, **kwargs)
        if not parsed.is_set():
            parsed.set()
            assert release.wait(8)
        return result

    monkeypatch.setattr(scheduler, "pair", hold_first)
    with signed(sandbox(paths, scan)) as t:
        permit(t, 1, ["system", "personal"])
        assert not reads.called and not call(t, "sources")
        pending = []
        pool = t.state.scheduler.pool
        submit = pool.submit
        with monkeypatch.context() as m:
            m.setattr(pool, "submit", lambda fn: pending.append(submit(fn)))
            src = connect(t, choice(first, "codex"), automatic=action == "manual")["sources"][0]
        try:
            assert parsed.wait(5)
            scan.side_effect = PermissionError
            assert not permit(t, 3, ["personal"])["apps"]
            permit(t, 4, ["personal"], False)
            if action != "scan_only":
                route = "sources/" + src["id"]
                changed = call(t, route, "PATCH", enabled=action == "manual", **consent(src))
                assert changed["recent"]["state"] == "paused"
                if action == "resume":
                    changed = call(t, route, "PATCH", enabled=True, **consent(changed))
                assert launch(t, src, 409)["error"]["code"] == "stale_version"
            other = connect(t, choice(second, "other", name="乙工具"), version=5, automatic=False)
            assert wait(t, other["sources"][0]["recent"])["state"] == "done"
        finally:
            release.set()
        # A paused job is visible immediately. Wait for the old worker itself to finish.
        pending[0].result(timeout=6)
        kept = action == "scan_only"
        assert wait(t, src["recent"])["state"] == ("done" if kept else "paused")
        with t.state.db() as db:
            assert bool(db.get(Source, src["id"]).checkpoint) == kept
        before = call(t, "sources")
    with signed(sandbox(paths, scan)) as t:
        assert call(t, "sources") == before and scan.call_count == 2
        assert [c.args[0] for c in reads.call_args_list] == [first, second]
        assert call(t, "library")["total"] == (2 if kept else 1)
        if action == "resume":
            assert sync(t, changed)["added"] == 1
        if action == "pause":
            assert launch(t, changed, 409)["error"]["code"] == "paused"


@pytest.mark.parametrize("locations", [[], ["home"], ["system", "system"], {}, ["system", None]])
def test_stale_or_unknown_saved_locations_never_grant_access(paths, locations):
    scan = Mock(return_value=({}, False))
    with signed(sandbox(paths, scan)) as t:
        with t.state.db.begin() as db:
            row = db.get(AppDiscovery, OWNER)
            row.scan_enabled = True
            row.scan_locations = locations
    with signed(sandbox(paths, scan)) as t:
        assert not call(t, "discovery")["scan_enabled"]
        call(t, "discovery/rescan", "POST", 409, version=1, confirm=True)
    assert not scan.called


@pytest.mark.parametrize(
    "groups",
    [
        ("system",),
        ("personal",),
        ("commands",),
        ("system", "commands"),
        ("system", "personal", "commands"),
    ],
)
def test_inventory_resolves_only_fixed_matching_groups(groups, monkeypatch, tmp_path):
    from pathlib import Path

    monkeypatch.setattr(Path, "home", classmethod(lambda _: tmp_path))
    observe = Mock(return_value=({}, False))
    monkeypatch.setattr(installed, "scan", observe)
    installed.installed_applications(groups)
    apps, bins = observe.call_args.args
    assert set(apps) == (
        {Path("/Applications"), Path("/Applications/Utilities")} if "system" in groups else set()
    ) | (
        {tmp_path / "Applications", tmp_path / "Applications/Chrome Apps.localized"}
        if "personal" in groups
        else set()
    )
    assert set(bins) == (
        {
            Path("/opt/homebrew/bin"),
            Path("/usr/local/bin"),
            tmp_path / ".local/bin",
            tmp_path / "bin",
            tmp_path / ".bun/bin",
            tmp_path / ".npm-global/bin",
        }
        if "commands" in groups
        else set()
    )
    for invalid in ([], ["~/"], ["personal", "private"]):
        with pytest.raises(ValueError):
            installed.installed_applications(invalid)
    assert observe.call_count == 1


def test_previous_version_inventory_survives_without_becoming_permission(paths):
    from alembic.config import Config as AlembicConfig
    from sqlalchemy import URL, create_engine

    from alembic import command
    from app.core.config import BACKEND, Config

    Config(paths)
    engine = create_engine(URL.create("sqlite", database=str(paths.data / "shizhi.sqlite3")))
    config = AlembicConfig()
    config.set_main_option("script_location", str(BACKEND / "alembic"))
    with engine.begin() as db:
        config.attributes["connection"] = db
        command.upgrade(config, "0005_discovery")
        db.exec_driver_sql(
            "INSERT INTO app_discovery(owner_id,version,scanned_at,apps,partial,dismissed) VALUES (?,?,?,?,?,?)",
            (OWNER, 12, 123, '{"orca":"Orca"}', 0, 1),
        )
    engine.dispose()
    scan = Mock(return_value=(MENU, False))
    with signed(sandbox(paths, scan)) as t:
        row = call(t, "discovery")
        assert row["apps"][0]["key"] == "orca" and row["version"] == 12
        assert not row["scan_enabled"] and row["scan_locations"] == []
        assert not call(t, "sources")
        call(t, "discovery/rescan", "POST", 409, version=12, confirm=True)
        assert not scan.called
        assert permit(t, 12, ["personal"])["scan_enabled"]
        scan.assert_called_once_with(("personal",))
