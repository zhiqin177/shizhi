"""Desktop-shaped synthetic workspaces. All data, times and permissions are disposable."""

import os
from datetime import datetime

import pytest
from library_support import call
from pydantic import ValidationError
from test_project_folder import desktop, follow, status_choice
from test_project_index import act, code, decide, pick, read

from app.core.config import OWNER
from app.core.errors import AppError
from app.repositories.owned import snapshot, writing
from app.schemas.project_daily import Schedule
from app.services import project_daily
from app.services.project_index import INTERVAL
from app.services.research import SHANGHAI
from app.tools import project_folder


def local(value):
    return int(datetime.fromisoformat(value).replace(tzinfo=SHANGHAI).timestamp() * 1000)


def status(t, owner=OWNER):
    with snapshot(t.state.db) as db:
        return project_daily.listing(db, owner).model_dump()["roots"]


def set_daily(t, root, at, owner=OWNER):
    data = Schedule(confirm=True, version=root["version"], at=at)
    with writing(t.state.db) as db:
        result = project_daily.schedule(db, owner, root["id"], data, t.state.scheduler.clock())
        assert result == project_daily.listing(db, owner)
    t.state.project_checks.cancel(owner, root["id"])
    return next(r for r in result.model_dump()["roots"] if r["id"] == root["id"])


def due(t):
    t.state.scheduler.projects_due(t.state.scheduler.stop)


@pytest.mark.parametrize(
    "bad",
    [
        {"at": "8:30"},
        {"at": "24:00"},
        {"at": "08:60"},
        {"at": "08:30:00"},
        {"at": " 08:30"},
        {"at": "08:30\n"},
        {"at": 830},
        {"at": True},
        {"confirm": 1},
        {"confirm": False},
        {"version": True},
        {"version": 0},
        {"automatic": True},
        {"follow": True},
        {"next_check": 43},
        {"path": "fictional"},
        {"timezone": "UTC"},
    ],
)
def test_schedule_requires_a_canonical_local_time_explicit_consent_and_version(bad):
    with pytest.raises(ValidationError):
        Schedule.model_validate({"at": "08:30", "confirm": True, "version": 1} | bad)


def test_only_explicit_null_pauses():
    with pytest.raises(ValidationError):
        Schedule.model_validate({"confirm": True, "version": 1})
    for at in (None, "00:00", "23:59"):
        assert Schedule(confirm=True, version=1, at=at).at == at


def test_daily_schedule_survives_restart_coalesces_missed_checks_and_creates_only_pending(
    paths, tmp_path, monkeypatch
):
    now = local("2026-12-30 23:58")
    folder = tmp_path / "虚构定时工作区"
    code(folder, "纸船")
    with desktop(paths, clock=lambda: now) as t:
        root = pick(t, monkeypatch, folder)
        (first,) = status(t)
        assert first == {
            "id": root["id"],
            "version": 1,
            "mode": "manual",
            "at": None,
            "next_check": None,
            "checked_at": now,
            "attempted_at": now,
            "issue": None,
            "pending_count": 1,
            "activities": [],
        }
        ignored = decide(t, root, "纸船", "ignore")
        plan = set_daily(t, ignored, "00:00")
        assert plan["next_check"] == local("2026-12-31 00:00") and plan["mode"] == "daily"
        assert plan["at"] == "00:00" and plan["pending_count"] == 0
        assert plan["version"] == ignored["version"] + 1
        assert status(t) == [plan] and status(t, "fictional-other") == []
        assert read(t)[0]["automatic"] and "daily_at" not in read(t)[0]
        with pytest.raises(AppError, match="stale_version"):
            set_daily(t, ignored, None)
        with pytest.raises(AppError, match="not_found"):
            set_daily(t, plan, "12:30", "fictional-other")
        assert status(t) == [plan]
        now = plan["next_check"] - 1
        due(t)
        assert status(t) == [plan]

    code(folder, "虚构天气")
    original = project_folder.scan_root
    scanned = []

    def count_scans(*args):
        scanned.append(now)
        return original(*args)

    monkeypatch.setattr(project_folder, "scan_root", count_scans)
    monkeypatch.setattr(project_folder, "select_root", lambda: pytest.fail("picker reopened"))
    now = local("2027-01-03 15:00")
    with desktop(paths, clock=lambda: now) as t:
        assert status(t) == [plan] and not scanned
        due(t)
        due(t)
        (result,) = status(t)
        assert scanned == [now] and result["pending_count"] == 1
        assert result["next_check"] == local("2027-01-04 00:00")
        assert result["checked_at"] == result["attempted_at"] == now
        assert result["version"] == plan["version"] + 1
        assert {e["name"]: e["state"] for e in read(t)[0]["entries"]} == {
            "纸船": "ignored",
            "虚构天气": "pending",
        }
        assert not call(t, "projects")["projects"] and not call(t, "sources")
        assert not t.state.accounts.calls
    with desktop(paths, clock=lambda: now) as t:
        due(t)
        assert status(t) == [result] and scanned == [now]
        now = result["next_check"]
        due(t)
        due(t)
        assert len(scanned) == 2
        paused = set_daily(t, status(t)[0], None)
        assert paused["mode"] == "manual" and paused["at"] is paused["next_check"] is None
        now += 7 * 86_400_000
        due(t)
        assert status(t) == [paused] and len(scanned) == 2
        act(t, paused, "revoke")
        due(t)
        assert not status(t) and len(scanned) == 2


def test_old_manual_interval_and_explicit_refresh_keep_the_intended_plan(paths, tmp_path, monkeypatch):
    now = local("2026-12-29 09:17")
    folder = tmp_path / "虚构手动工作区"
    code(folder)
    with desktop(paths, clock=lambda: now) as t:
        root = pick(t, monkeypatch, folder, automatic=True)
        (legacy,) = status(t)
        assert legacy["mode"] == "interval" and legacy["at"] is None
        assert legacy["next_check"] == now + INTERVAL
        daily = set_daily(t, root, "09:17")
        assert daily["next_check"] == local("2026-12-30 09:17")
        now += 30 * 60 * 1000
        manual_run = act(t, daily, "refresh")
        assert status(t)[0]["next_check"] == daily["next_check"]
        interval = act(t, manual_run, "schedule", automatic=True)
        (legacy,) = status(t)
        assert legacy["mode"] == "interval" and legacy["at"] is None
        assert legacy["next_check"] == now + INTERVAL
        daily = set_daily(t, interval, "23:59")
        assert daily["next_check"] == local("2026-12-29 23:59")
        manual = act(t, daily, "schedule", automatic=False)
        (last,) = status(t)
        assert last["mode"] == "manual" and last["at"] is last["next_check"] is None
        assert not manual["automatic"] and manual["version"] == last["version"]


def test_activity_is_only_a_followed_project_metadata_observation(paths, tmp_path, monkeypatch):
    folder = tmp_path / "虚构源码活动区"
    product = code(folder, "风筝")
    source = product / "engine/forecast.py"
    old = local("2025-03-01 07:00") // 1000
    os.utime(source, (old, old))
    code(folder, "另一候选")
    now = local("2026-12-30 08:30")
    with desktop(paths, clock=lambda: now) as t:
        root = pick(t, monkeypatch, folder)
        root = decide(t, root, "风筝", "add")
        root = decide(t, root, "另一候选", "add")
        assert status(t)[0]["activities"] == []
        candidate = next(p for p in call(t, "reading/projects")["projects"] if p["name"] == "风筝")
        project = follow(t, candidate)["project"]
        key = project["id"]
        before = call(t, "projects/" + key)
        daily = set_daily(t, root, "08:31")
        assert daily["activities"] == [
            {"project_id": key, "activity": "unknown", "latest_at": old * 1000}
        ]
        (product / "PRD.md").write_text("虚构文档，不是源码")
        now = daily["next_check"]
        due(t)
        (checked,) = status(t)
        assert checked["activities"][0]["activity"] == "unchanged"
        os.utime(source, (old + 50, old + 50))
        now = checked["next_check"]
        due(t)
        (changed,) = status(t)
        assert changed["activities"] == [
            {"project_id": key, "activity": "changed", "latest_at": (old + 50) * 1000}
        ]
        assert call(t, "projects/" + key) == before
        assert str(folder) not in str(changed) and "风筝" not in str(changed)
        assert not call(t, "sources") and not t.state.accounts.calls
    with desktop(paths, clock=lambda: now) as t:
        assert status(t) == [changed]
        # A new older source leaves the maximum timestamp alone but changes the source count.
        second = source.with_name("extra.py")
        second.write_text("fictional")
        os.utime(second, (old, old))
        root = act(t, changed, "refresh")
        assert status(t)[0]["activities"] == changed["activities"]
        second.write_text("fictional updated size")
        os.utime(second, (old, old))
        root = act(t, root, "refresh")
        assert status(t)[0]["activities"] == changed["activities"]
        assert call(t, "projects/" + key) == before
        moved = product.rename(tmp_path / "虚构移出")
        root = act(t, root, "refresh")
        assert status(t)[0]["activities"] == [
            {"project_id": key, "activity": "missing", "latest_at": None}
        ]
        moved.rename(product)
        root = act(t, root, "refresh")
        assert status(t)[0]["activities"][0]["activity"] == "unknown"
        for file in (second, source):
            os.utime(file, (0, 0))
        root = act(t, root, "refresh")
        act(t, root, "refresh")
        assert status(t)[0]["activities"] == [
            {"project_id": key, "activity": "unknown", "latest_at": None}
        ]
        assert call(t, "projects/" + key) == before
        finished = status_choice(t, project, "finished", 200)["project"]
        assert len(status(t)[0]["activities"]) == 1
        follow(t, finished, value=False)
        assert status(t)[0]["activities"] == []


def test_failed_checks_keep_last_good_data_and_do_not_replay_activity(paths, tmp_path, monkeypatch):
    folder = tmp_path / "虚构故障工作区"
    code(folder)
    now = local("2026-12-01 07:55")
    with desktop(paths, clock=lambda: now) as t:
        root = decide(t, pick(t, monkeypatch, folder), "风筝", "add")
        follow(t, call(t, "reading/projects")["projects"][0])
        code(folder, "风筝", "src/extra.py")
        code(folder, "新发现")
        plan = set_daily(t, root, "08:00")
        now = plan["next_check"]
        due(t)
        (success,) = status(t)
        assert success["activities"][0]["activity"] == "changed" and success["pending_count"] == 1
        now = success["next_check"]
        with monkeypatch.context() as scope:
            scope.setattr(project_folder, "MAX_SCAN_ENTRIES", 1)
            with pytest.raises(AppError, match="project_scan_limit"):
                due(t)
            due(t)
        (failed,) = status(t)
        assert failed["issue"] and failed["activities"][0]["activity"] == "unknown"
        assert failed["activities"][0]["latest_at"] is None
        assert failed["mode"] == "daily" and failed["next_check"] == local("2026-12-03 08:00")
        assert failed["checked_at"] == success["checked_at"] and failed["attempted_at"] == now
        assert failed["pending_count"] == 1
        now = failed["next_check"]
        due(t)
        (recovered,) = status(t)
        assert not recovered["issue"] and recovered["checked_at"] == now
        assert recovered["activities"][0]["activity"] == "unchanged"
        folder.rename(tmp_path / "旧位置")
        code(folder, "虚构替换")
        now = recovered["next_check"]
        with pytest.raises(AppError, match="project_root_changed"):
            due(t)
        (stopped,) = status(t)
        assert stopped["mode"] == "manual" and stopped["at"] is stopped["next_check"] is None
        assert stopped["issue"] and stopped["attempted_at"] == now
        with pytest.raises(AppError, match="project_root_changed"):
            set_daily(t, stopped, "15:00")
        assert "虚构替换" not in str(read(t))


@pytest.mark.parametrize("operation", ["pause", "revoke"])
def test_schedule_change_cancels_an_inflight_check(paths, tmp_path, monkeypatch, operation):
    folder = tmp_path / "虚构并发工作区"
    code(folder)
    now = local("2026-12-01 07:55")
    with desktop(paths, clock=lambda: now) as t:
        scheduled = set_daily(t, pick(t, monkeypatch, folder), "08:00")
        now = scheduled["next_check"]
        code(folder, "不应发布")
        scan = project_folder.scan_root

        def during(*args):
            result = scan(*args)
            assert args[-1]()
            if operation == "pause":
                set_daily(t, scheduled, None)
            else:
                act(t, scheduled, "revoke")
            assert not args[-1]()
            return result

        monkeypatch.setattr(project_folder, "scan_root", during)
        with pytest.raises(AppError, match="stale_version" if operation == "pause" else "not_found"):
            due(t)
        assert "不应发布" not in str(read(t))
        if operation == "pause":
            assert status(t)[0]["mode"] == "manual"
        else:
            assert status(t) == []


def test_only_explicitly_scheduled_grant_runs_and_bulk_sightings_survive_checks(
    paths, tmp_path, monkeypatch
):
    folder = tmp_path / "虚构百项工作区"
    other = tmp_path / "虚构手动目录"
    for i in range(96):
        code(folder, f"虚构星座{i:03}")
    code(other, "虚构手动项目")
    now = local("2026-12-21 21:00")
    with desktop(paths, clock=lambda: now) as t:
        root = pick(t, monkeypatch, folder)
        untouched = pick(t, monkeypatch, other)
        assert root["id"] != untouched["id"]
        assert root["name"] == folder.name and untouched["name"] == other.name
        assert root["checked_at"] == untouched["checked_at"] == now
        manual = next(r for r in status(t) if r["id"] == untouched["id"])
        planned = set_daily(t, root, "22:10")
        assert planned["pending_count"] == 96
        code(folder, "虚构新项目")
        code(other, "不应被查到")
        original = project_folder.scan_root
        scanned = []

        def only_selected(location, *args):
            assert location == str(folder)
            scanned.append(now)
            return original(location, *args)

        monkeypatch.setattr(project_folder, "scan_root", only_selected)
        now = planned["next_check"]
        due(t)
        for _ in range(2):
            rows = {r["id"]: r for r in status(t)}
            assert rows[untouched["id"]] == manual
            assert rows[root["id"]]["pending_count"] == 97
            assert not rows[root["id"]]["activities"]
            assert "不应被查到" not in str(read(t))
            assert scanned == [now]
        assert not call(t, "projects")["projects"]
