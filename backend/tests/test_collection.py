"""Collection plans. All jobs run against isolated synthetic folders with a controllable clock."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime
from types import SimpleNamespace

import pytest
from conftest import FakeAccounts, open_client, sign_in
from library_support import call, consent, grant, sync, wait
from sqlalchemy import func, select
from test_app_discovery import MENU, allow
from test_grok_daily import A, B, deliver

from app.core.config import OWNER
from app.main import create_app
from app.models.library import SyncRun
from app.repositories.owned import writing
from app.schemas.collection import parse_plan
from app.services.collection import HOUR_MS, reserve_slot, upcoming
from app.services.research import SHANGHAI
from app.tools import conversations

MANUAL = {"mode": "manual"}
THREE = {"mode": "interval", "hours": 3}
EVERY_DAY = list(range(1, 8))
WORK = [1, 2, 3, 4, 5]


def fixed(*times, days=None):
    return {"mode": "fixed", "days": EVERY_DAY if days is None else days, "times": list(times)}


def at(value):
    return int(datetime.fromisoformat(value).replace(tzinfo=SHANGHAI).timestamp() * 1000)


def create(t, plan, *, kind="grok_folder", folder=None):
    return call(
        t,
        "sources",
        "POST",
        201,
        confirm=True,
        kind=kind,
        location=str(folder or t.folder),
        schedule=plan,
    )


def change(t, row, status=200, **kwargs):
    return call(t, "sources/" + row["id"], "PATCH", status, **consent(row), **kwargs)


def run_count(t):
    with t.state.db() as db:
        return db.scalar(select(func.count()).select_from(SyncRun))


def tick(t, stamp):
    t.now = stamp
    t.state.scheduler.check_due()
    row = call(t, "sources")[0]
    if row["recent"]:
        wait(t, row["recent"])
    return call(t, "sources")[0]


@pytest.mark.parametrize(
    "bad",
    [
        {},
        None,
        {"mode": "x"},
        {"mode": "manual", "days": [1]},
        *[
            {"mode": "interval", "hours": value}
            for value in (None, 0, -1, False, True, 1.5, "3", 10000)
        ],
        *[
            fixed(value)
            for value in ("", "9:00", "24:00", "12:60", "09:00:30", "08:1", "14:6a", "22::00", 1)
        ],
        *[fixed("09:00", days=value) for value in ([], [0], [8], [True], ["3"], [2, 2], [-1])],
        fixed(),
        fixed("07:00", "07:00"),
        {"mode": "fixed", "days": [1], "times": ["11:30"], "hours": 2},
    ],
)
def test_invalid_plan_cannot_start_anything(t, bad):
    call(t, "collection/preview", "POST", 422, schedule=bad)
    if bad is not None:
        call(t, "sources", "POST", 422, kind="orca", confirm=True, schedule=bad)
    assert not call(t, "sources") and not run_count(t)


def test_private_preview_needs_owner_and_refuses_conflicting_fields(context):
    call(context, "collection/preview", "POST", 401, schedule=THREE)
    sign_in(context.client)
    call(context, "collection/preview", "POST", 422, schedule=THREE, location="irrelevant")
    call(context, "collection/preview", "POST", 422, schedule=MANUAL, anchor=0)
    call(context, "collection/preview", "POST", 422, schedule=THREE, anchor=at("2099-01-01"))
    assert not context.calls and not call(context, "sources")


def test_preview_calendar_order_minute_precision_and_year_boundary(t):
    t.now = at("2026-12-31T08:31")
    first = call(t, "collection/preview", "POST", schedule=fixed("17:38", "08:31", days=[5, 4, 1]))
    assert first["timezone"] == "Asia/Shanghai"
    assert first["schedule"] == fixed("08:31", "17:38", days=[1, 4, 5])
    assert first["next_runs"] == list(
        map(at, ["2026-12-31T17:38", "2027-01-01T08:31", "2027-01-01T17:38"])
    )
    weekend = call(t, "collection/preview", "POST", schedule=fixed("00:00", days=[7]))
    assert weekend["next_runs"] == list(map(at, ["2027-01-03", "2027-01-10", "2027-01-17"]))
    assert call(t, "collection/preview", "POST", schedule=MANUAL)["next_runs"] == []
    assert not call(t, "sources") and not run_count(t)


@pytest.mark.parametrize("hours", [1, 3, 7, 24, 27, 96, 168, 9999])
def test_hours_extend_across_days_and_existing_anchor_is_used(t, hours):
    x = hours * HOUR_MS
    start = t.now - 5 * x - 80_000
    value = call(
        t, "collection/preview", "POST", schedule={"mode": "interval", "hours": hours}, anchor=start
    )
    assert value["next_runs"] == [start + step * x for step in (6, 7, 8)]
    assert run_count(t) == 0


def test_due_early_grok_slots_work_after_first_delivery_without_legacy_retry(t):
    t.now = at("2026-12-31T06:55")
    row = create(t, fixed("07:15", "08:20", "18:03"))
    first = at("2026-12-31T07:15")
    assert row["automatic"] and row["next_collection_at"] == first and not row["recent"]
    first_file = deliver(t.folder / "新闻早报.md", A, at=first - 1000)
    assert tick(t, first - 1)["recent"] is None
    assert tick(t, first)["recent"]["stats"]["added"] == 1
    assert run_count(t) == 1
    next_slot = at("2026-12-31T08:20")
    deliver(first_file, A, B, at=next_slot - 1000)
    assert tick(t, next_slot)["recent"]["state"] == "done"
    assert run_count(t) == 2
    groups = call(t, "news")["groups"]
    assert len(groups) == 1 and groups[0]["total"] == 2
    assert {article["kind"] for article in groups[0]["evidence"]} == {"announcement", "benchmark"}
    assert tick(t, at("2026-12-31T09:30"))["next_collection_at"] == at("2026-12-31T18:03")
    assert run_count(t) == 2
    assert tick(t, at("2026-12-31T18:03"))["next_collection_at"] == at("2027-01-01T07:15")
    assert run_count(t) == 3


def test_manual_sync_does_not_shift_custom_interval_and_missed_slots_coalesce(t):
    start = t.now
    row = create(t, THREE, kind="reports")
    assert row["next_collection_at"] == start + 3 * HOUR_MS
    assert not tick(t, start + 2 * HOUR_MS)["recent"]
    sync(t, row)
    assert run_count(t) == 1
    assert tick(t, start + 3 * HOUR_MS)["next_collection_at"] == start + 6 * HOUR_MS
    assert run_count(t) == 2
    assert tick(t, start + 13 * HOUR_MS)["next_collection_at"] == start + 15 * HOUR_MS
    assert run_count(t) == 3
    tick(t, t.now)
    assert run_count(t) == 3
    assert call(t, "sources")[0]["last_success"] == t.now


def test_fixed_schedule_respects_skipped_days_and_today_only():
    rule = parse_plan(fixed("08:05", "16:15", days=WORK))
    fri = at("2026-12-25T16:15")
    sat = at("2026-12-26T16:15")
    mon = at("2026-12-28T08:05")
    assert reserve_slot(rule, fri, sat) == (None, mon)
    assert reserve_slot(rule, fri, mon - 1) == (None, mon)
    assert reserve_slot(rule, fri, mon) == (mon, at("2026-12-28T16:15"))
    assert reserve_slot(rule, fri, at("2026-12-28T20:00")) == (mon, at("2026-12-29T08:05"))
    assert reserve_slot(rule, None, mon) == (None, None)
    assert upcoming(parse_plan(fixed("00:00")), at("2028-02-28T23:59"))[0] == at("2028-02-29")


def test_source_schedule_update_pause_resume_and_manual_dont_inherit_old_slots(t):
    row = create(t, THREE)
    assert change(t, row, enabled=True, schedule=THREE) == row
    change(t, row, 422, enabled=True, schedule=THREE, automatic=False)
    change(t, row, 422, enabled=False, schedule=THREE)
    change(t, row, 422, enabled=True, automatic=True, schedule=MANUAL)
    changed = change(t, row, enabled=True, schedule=fixed("13:44"))
    assert changed["version"] == row["version"] + 1
    assert change(t, row, 409, enabled=True, schedule=THREE)["error"]["code"] == "stale_version"
    assert not tick(t, at("2026-12-31T12:59"))["recent"]
    paused = change(t, changed, enabled=False)
    assert paused["next_collection_at"] is None
    assert not tick(t, at("2027-01-04T15:00"))["recent"]
    resumed = change(t, paused, enabled=True, automatic=True)
    assert resumed["schedule"] == fixed("13:44")
    assert resumed["next_collection_at"] == at("2027-01-05T13:44")
    manual = change(t, resumed, enabled=True, schedule=MANUAL)
    assert not manual["automatic"] and manual["next_collection_at"] is None
    assert not tick(t, at("2027-01-06T16:00"))["recent"]


def test_two_sources_never_change_one_anothers_frequency(t, tmp_path):
    folder = tmp_path / "reports"
    folder.mkdir()
    grok = create(t, fixed("19:09"))
    other = create(t, THREE, kind="reports", folder=folder)
    t.now = other["next_collection_at"]
    t.state.scheduler.check_due()
    stored = {r["id"]: r for r in call(t, "sources")}
    assert stored[grok["id"]] == grok
    assert wait(t, stored[other["id"]]["recent"])["state"] == "done"
    change(t, other, enabled=True, schedule=fixed("12:30", days=[7]))
    assert next(r for r in call(t, "sources") if r["id"] == grok["id"]) == grok


def test_legacy_source_upgrading_keeps_authorization_and_stops_five_minute_poll(t):
    old = grant(t, "reports", t.folder, automatic=True)
    assert old["schedule"] is None
    new = change(t, old, enabled=True, schedule=THREE)
    assert not tick(t, t.now + 600000)["recent"]
    assert new["automatic"] and new["next_collection_at"]
    assert tick(t, new["next_collection_at"])["recent"]["state"] == "done"


def test_repeated_scheduler_wakeups_are_idempotent(t):
    row = create(t, THREE, kind="reports")
    t.now = row["next_collection_at"]
    with ThreadPoolExecutor(max_workers=5) as pool:
        list(pool.map(lambda _: t.state.scheduler.check_due(), range(10)))
    assert wait(t, call(t, "sources")[0]["recent"])["state"] == "done"
    assert run_count(t) == 1
    assert call(t, "sources")[0]["next_collection_at"] == t.now + 3 * HOUR_MS


@contextmanager
def isolated(paths, state, demo=False):
    app = create_app(
        paths,
        clock=lambda: state.now,
        accounts=FakeAccounts(),
        generate=lambda *_: pytest.fail("Model request during collection"),
        discoverer=lambda _: (MENU, False),
        demonstration=demo,
        legacy_ui=False,
    )
    with open_client(app) as client:
        sign_in(client)
        state.client = client
        state.state = app.state
        yield state


def test_clock_and_scheduled_slot_survive_restart_even_if_worker_interrupted(paths, tmp_path):
    clock = SimpleNamespace(now=at("2026-12-31T22:27"), folder=tmp_path / "reports")
    clock.folder.mkdir()
    with isolated(paths, clock) as t:
        src = create(t, THREE, kind="reports")
        t.now = src["next_collection_at"]
        with writing(t.state.db) as db:
            job = t.state.scheduler.prepare(db, OWNER, src["id"], src["version"], automatic=True)
            assert job.state == "queued"
        assert call(t, "sources")[0]["next_collection_at"] == t.now + 3 * HOUR_MS
    with isolated(paths, clock) as t:
        recovered = call(t, "sources")[0]
        assert recovered["schedule"] == THREE and recovered["next_collection_at"] == t.now
        assert recovered["recent"]["state"] == "interrupted"
        after = tick(t, t.now + 2 * 60_000)
        assert after["recent"]["state"] == "done"
        assert after["next_collection_at"] == at("2027-01-01T04:27")
    with isolated(paths, clock) as t:
        assert tick(t, t.now) == after and run_count(t) == 2


def test_changing_frequency_cancels_already_reserved_old_job(t):
    src = create(t, THREE, kind="reports")
    t.now = src["next_collection_at"]
    with writing(t.state.db) as db:
        old = t.state.scheduler.prepare(db, OWNER, src["id"], src["version"], automatic=True)
    changed = change(t, src, enabled=True, schedule=fixed("18:43"))
    assert changed["recent"]["state"] == "paused"
    t.state.scheduler.dispatch(OWNER, old, src["kind"])
    assert not wait(t, changed["recent"])["stats"]["checked"]
    assert call(t, "sources")[0]["next_collection_at"] == at("2026-12-31T18:43")


def test_discovery_allows_independent_rules_and_never_reads_on_save(paths, monkeypatch):
    state = SimpleNamespace(now=at("2026-12-31T18:21"))
    with isolated(paths, state) as t:
        monkeypatch.setattr(conversations, "local_location", lambda *_: pytest.fail("read at grant"))
        allow(t)
        choices = [
            {"app": "orca", "mode": "native", "schedule": THREE},
            {"app": "grok", "mode": "native", "schedule": fixed("08:17", "19:06", days=[1, 3, 5])},
            {"app": "codex", "mode": "native", "schedule": MANUAL},
        ]
        for bad in (
            dict(automatic=True),
            dict(confirm=False),
            dict(choices=[choices[0], {"app": "grok", "mode": "native"}]),
        ):
            options = {"choices": choices, "confirm": True, "version": 2, **bad}
            call(t, "discovery/connect", "POST", 422, **options)
            assert not call(t, "sources")
        rows = call(t, "discovery/connect", "POST", 201, choices=choices, confirm=True, version=2)[
            "sources"
        ]
        assert [r["schedule"] for r in rows] == [c["schedule"] for c in choices]
        assert [r["next_collection_at"] for r in rows] == [
            t.now + 3 * HOUR_MS,
            at("2027-01-01T08:17"),
            None,
        ]
        assert not run_count(t)


def test_demo_preview_leaves_all_grants_untouched(paths):
    state = SimpleNamespace(now=at("2026-12-31T08:00"))
    with isolated(paths, state, demo=True) as t:
        t.state.simulated_collection = True
        assert len(call(t, "collection/preview", "POST", schedule=THREE)["next_runs"]) == 3
        call(t, "sources", "POST", 403, kind="orca", schedule=THREE, confirm=True)
        call(
            t,
            "sources/" + "a" * 32,
            "PATCH",
            403,
            schedule=THREE,
            version=1,
            enabled=True,
            confirm=True,
        )
        call(t, "sources/" + "a" * 32 + "/sync", "POST", 403, version=1, confirm=True)
        assert not call(t, "sources") and not run_count(t)


def test_every_minute_can_be_previewed_without_registering_a_source(t):
    all_minutes = [f"{h:02}:{m:02}" for h in range(24) for m in range(60)]
    plan = fixed(*all_minutes, days=[7])
    preview = call(t, "collection/preview", "POST", schedule=plan)
    assert len(preview["next_runs"]) == 3 and preview["schedule"] == plan
    call(t, "collection/preview", "POST", 422, schedule=fixed(*all_minutes, "00:00", days=[7]))
    call(t, "collection/preview", "POST", 413, schedule=plan, excess="x" * 65536)
    assert not call(t, "sources") and not run_count(t)
