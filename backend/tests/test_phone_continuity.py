"""In-process phone and desktop endpoints, with a shared virtual clock and fictitious daily."""

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import pytest
from conftest import PREFIX, FakeAccounts, open_client, sign_in
from fastapi.testclient import TestClient
from library_support import call, grant, sync
from sqlalchemy import func, select
from test_brief_issues import EVENING, HOUR, NOON
from test_grok_daily import NINE, A, B, E, deliver
from test_progress import (
    decide,
    detail,
    legacy_pending,
    progress_inputs,
    propose,
    stored_changes,
    supporting,
    update,
)
from test_reading_devices import HEADERS, SITE, approve_migrated, mobile_site, packet, scanned, send

from app.main import create_app
from app.models import library
from app.models.briefs import Issue
from app.models.insights import PressLine
from app.models.library import SyncRun
from app.models.tables import Job
from app.reader import reader_app
from app.services import phones
from app.tools import daily


@contextmanager
def endpoints(paths, moment, monkeypatch):
    def clock():
        return moment.now

    monkeypatch.setattr(phones, "now_ms", clock)
    app = create_app(
        paths,
        reader=mobile_site,
        accounts=FakeAccounts(),
        clock=clock,
        generate=lambda *_: pytest.fail("phone reading may not call a model"),
    )
    with open_client(app) as admin:
        sign_in(admin)
        reader = reader_app(app.state.db, app.state.endpoint, clock)
        with TestClient(reader, base_url=SITE, client=("127.0.0.1", 41234), headers=HEADERS) as phone:
            yield SimpleNamespace(client=admin, phone=phone, state=app.state)


def counts(t):
    with t.state.db() as db:
        return tuple(
            db.scalar(select(func.count()).select_from(table))
            for table in (Issue, PressLine, SyncRun, Job)
        )


def project_clock(monkeypatch):
    # The scheduler clock alone does not affect the stored event and proposal timestamps.
    moment = SimpleNamespace(now=NINE)
    monkeypatch.setattr(library, "time", SimpleNamespace(time_ns=lambda: moment.now * 1_000_000))
    return moment


def check_pending(t, phone, expected, active, **params):
    desktop = call(t, "briefs", **params)
    reader = send(t, phone, **params)
    assert reader == desktop
    assert len(reader["actions"]) == active
    assert reader["pending"] == expected
    assert not any(value in str(reader) for value in ("等回访", "主进度.md", "2026-08-23", "回访.md"))
    return reader


def test_legacy_group_count_in_new_issues_and_live_reading(paths, tmp_path, monkeypatch):
    moment = project_clock(monkeypatch)
    with endpoints(paths, moment, monkeypatch) as t:
        phone = scanned(t)
        approve_migrated(t, phone)
        card, _, _ = legacy_pending(t, tmp_path, monkeypatch)
        current = detail(t, card)
        assert current["pending"] == 2
        check_pending(t, phone, 2, 1)
        moment.now = NOON
        assert t.state.scheduler.publish() == 1
        check_pending(t, phone, 2, 1, cutoff=NOON)
        moment.now += 1
        decide(t, current, "ignore", change=supporting(current, risk="等回访"))
        check_pending(t, phone, 1, 1)
        moment.now = EVENING
        assert t.state.scheduler.publish() == 1
        before = counts(t)
    with endpoints(paths, moment, monkeypatch) as t:
        for _ in range(2):
            check_pending(t, phone, 2, 1, cutoff=NOON)
            check_pending(t, phone, 1, 1, cutoff=EVENING)
            check_pending(t, phone, 1, 1)
        assert t.state.scheduler.publish() == 0 and counts(t) == before
        assert not t.state.accounts.calls


@pytest.mark.parametrize("state", ["paused", "completed"])
def test_delayed_issue_keeps_legacy_count_across_a_state_only_change(
    paths, tmp_path, monkeypatch, state
):
    moment = project_clock(monkeypatch)
    with endpoints(paths, moment, monkeypatch) as t:
        phone = scanned(t)
        approve_migrated(t, phone)
        card, _, _ = legacy_pending(t, tmp_path, monkeypatch)
        original = stored_changes(t, card)
        moment.now = NOON
        check_pending(t, phone, 2, 1)
        moment.now += 1
        held = update(t, detail(t, card), state=state)
        check_pending(t, phone, 0, 0)
        moment.now = EVENING + 1
        update(t, held, state="active")
        assert t.state.scheduler.publish() == 2
        check_pending(t, phone, 2, 1, cutoff=NOON)
        check_pending(t, phone, 0, 0, cutoff=EVENING)
        check_pending(t, phone, 2, 1)
        assert stored_changes(t, card) == original


@pytest.mark.parametrize("state", ["paused", "completed"])
@pytest.mark.parametrize("delay", [False, True])
def test_pending_counts_only_reviewable_projects_at_each_cutoff(
    paths, tmp_path, monkeypatch, state, delay
):
    moment = project_clock(monkeypatch)
    with endpoints(paths, moment, monkeypatch) as t:
        phone = scanned(t)
        approve_migrated(t, phone)
        card, main, _ = progress_inputs(t, tmp_path)
        propose(t, main, 12, "风险：等回访")
        live = detail(t, card)
        check_pending(t, phone, 1, 1)
        moment.now = NOON
        if not delay:
            assert t.state.scheduler.publish() == 1
        moment.now += 1
        held = update(t, live, state=state)
        assert held["changes"] == live["changes"]
        assert decide(t, held, status=409)["error"]["code"] == "review_closed"
        check_pending(t, phone, 0, 0)
        moment.now = EVENING
        if not delay:
            assert t.state.scheduler.publish() == 1
        moment.now += 1
        restored = update(t, held, state="active")
        assert restored["changes"] == live["changes"]
        assert not call(t, "sources")[0]["enabled"]
        if delay:
            assert t.state.scheduler.publish() == 2
        before = counts(t)
        check_pending(t, phone, 1, 1)
        check_pending(t, phone, 1, 1, cutoff=NOON)
        check_pending(t, phone, 0, 0, cutoff=EVENING)
        decide(t, restored, "ignore")
        check_pending(t, phone, 0, 1)
        check_pending(t, phone, 1, 1, cutoff=NOON)
        check_pending(t, phone, 0, 0, cutoff=EVENING)
        assert counts(t) == before and t.state.scheduler.publish() == 0


def test_distinct_projects_and_same_millisecond_state_order(paths, tmp_path, monkeypatch):
    moment = project_clock(monkeypatch)
    with endpoints(paths, moment, monkeypatch) as t:
        phone = scanned(t)
        approve_migrated(t, phone)
        projects = []
        for name in ("甲", "乙"):
            folder = tmp_path / name
            folder.mkdir()
            card, source, _ = progress_inputs(t, folder)
            propose(t, source, 12, "风险：等回访")
            projects.append(detail(t, card))
        check_pending(t, phone, 2, 2)
        moment.now = NOON
        paused = update(t, projects[0], state="paused")
        update(t, paused, state="active")
        update(t, projects[1], state="completed")
        check_pending(t, phone, 1, 1)
        assert t.state.scheduler.publish() == 1
        check_pending(t, phone, 1, 1, cutoff=NOON)


def test_unrelated_field_after_cutoff_does_not_redate_a_legacy_group(paths, tmp_path, monkeypatch):
    moment = project_clock(monkeypatch)
    with endpoints(paths, moment, monkeypatch) as t:
        phone = scanned(t)
        approve_migrated(t, phone)
        card, _, drop = legacy_pending(t, tmp_path, monkeypatch)
        original = detail(t, card)["changes"]
        moment.now = NOON
        check_pending(t, phone, 2, 1)
        moment.now += 1
        propose(t, drop, 15, "下一步：准备材料")
        check_pending(t, phone, 3, 1)
        assert t.state.scheduler.publish() == 1
        check_pending(t, phone, 2, 1, cutoff=NOON)
        current = detail(t, card)["changes"]
        assert all(c in current for c in original)


def test_later_field_convergence_cannot_merge_two_earlier_proposals(paths, tmp_path, monkeypatch):
    moment = project_clock(monkeypatch)
    with endpoints(paths, moment, monkeypatch) as t:
        phone = scanned(t)
        approve_migrated(t, phone)
        card, main, drop = progress_inputs(t, tmp_path)
        propose(t, main, 12, "截止日：2026-08-22", "风险：等回访")
        propose(t, drop, 13, "风险：等回访")
        moment.now = NOON
        check_pending(t, phone, 2, 1)
        # Only after noon do the two earlier rows both describe just the risk.
        moment.now += 1
        propose(t, main, 14, "截止日：2026-08-23")
        current = detail(t, card)
        decide(t, current, "ignore", change=supporting(current, risk="等回访"))
        check_pending(t, phone, 1, 1)
        moment.now = EVENING
        assert t.state.scheduler.publish() == 2
        check_pending(t, phone, 2, 1, cutoff=NOON)
        check_pending(t, phone, 1, 1, cutoff=EVENING)


_FIXTURES = Path(__file__).with_name("fixtures") / "legacy_0006_issues.json"


def previous_issue(sample: str, cutoff: int) -> dict:
    """Complete synthetic read replies captured from 0006, never inferred from the desk."""
    history = json.loads(_FIXTURES.read_text(encoding="utf-8"))
    expected_digest = "1810e4ce9b50c1070eea7e3e53679bf50202efa16c191e8c9f9649a66a535267"
    assert hashlib.sha256(_FIXTURES.read_bytes()).hexdigest() == expected_digest
    assert history["schema"] == "0006_scan_permission"
    expected = history["issues"][sample][str(cutoff)]
    assert expected["issue"]["cutoff"] == cutoff
    assert expected["news"] and all("stated_time" not in row for row in expected["news"])
    return expected


def assert_exact_reading(actual: dict, expected: dict) -> None:
    # Compare every field, duplicate, position and type. Python equality alone
    # treats False and 0 as interchangeable, unlike the JSON wire protocol.
    assert actual == expected
    assert json.dumps(actual, sort_keys=True, allow_nan=False) == json.dumps(
        expected, sort_keys=True, allow_nan=False
    )


def assert_previous_issue(t, actual: dict, cutoff: int, *, sample: str) -> None:
    expected = previous_issue(sample, cutoff)
    assert_exact_reading(actual, expected)
    # These nine public fixtures have no minute precision. Separately assert
    # the whole desktop response, never using it to build a phone expectation.
    desktop = call(t, "briefs", cutoff=cutoff)
    assert desktop["news"] and all(row["stated_time"] is False for row in desktop["news"])
    assert_exact_reading(
        desktop,
        expected | {"news": [row | {"stated_time": False} for row in expected["news"]]},
    )


def test_two_issue_refresh_revoke_restart_and_independent_pairing(paths, tmp_path, monkeypatch):
    moment = SimpleNamespace(now=NINE)
    with endpoints(paths, moment, monkeypatch) as t:
        first = scanned(t)
        approve_migrated(t, first)
        second = scanned(t)
        approve_migrated(t, second)
        file = deliver(tmp_path / "日报.md", A, B)
        source = grant(t, "grok_file", file)
        sync(t, source)
        assert send(t, first)["news_total"] == 2
        moment.now = NOON
        assert t.state.scheduler.publish() == 1
        assert send(t, first, cutoff=NOON)["news_total"] == 2
        moment.now += HOUR
        deliver(file, A, B, E, at=moment.now)
        sync(t, source)
        assert send(t, second)["news_total"] == 1
        moment.now = EVENING
        assert t.state.scheduler.publish() == 1
        assert counts(t) == (2, 3, 2, 0)

        def unexpected(*args, **kwargs):
            pytest.fail("refresh unexpectedly triggered collection or publication")

        with monkeypatch.context() as patch:
            patch.setattr(daily, "read_bytes", unexpected)
            patch.setattr(t.state.scheduler, "publish", unexpected)
            for _ in range(3):
                for cutoff, topics in ((NOON, ["弦音-2.0", "弦音-2.0"]), (EVENING, ["弦音-2.1"])):
                    report = send(t, first, cutoff=cutoff)
                    assert_previous_issue(t, report, cutoff, sample="two-editions")
                    assert [v["topic"] for v in report["news"]] == topics
                    assert [v["cutoff"] for v in report["history"]] == [EVENING, NOON]
                assert not send(t, second)["news"]
                assert send(t, second, before=EVENING)["history"][0]["cutoff"] == NOON
            for route in ("preferences", "bookmarks", "projects", "sources"):
                assert t.phone.put(PREFIX + route, json={}).status_code == 405
            assert not t.state.accounts.calls
        assert t.state.scheduler.publish() == 0
        assert counts(t) == (2, 3, 2, 0)
        call(t, "phones/" + first.id, "DELETE", confirm=True)
        for cutoff in (NOON, EVENING):
            send(t, first, status=401, cutoff=cutoff)
            assert_previous_issue(t, send(t, second, cutoff=cutoff), cutoff, sample="two-editions")

    with endpoints(paths, moment, monkeypatch) as t:
        send(t, first, "status", 401)
        send(t, first, status=401, cutoff=NOON)
        assert send(t, second, cutoff=EVENING)["news_total"] == 1
        assert counts(t) == (2, 3, 2, 0)
        moment.now = NINE + phones.DEVICE_MS
        send(t, second, status=401, cutoff=EVENING)
        assert sorted(v["state"] for v in call(t, "phones")["devices"]) == ["expired", "revoked"]


@pytest.mark.parametrize("change", ["revoked", "expired"])
@pytest.mark.parametrize("operation", ["read", "status"])
def test_authorization_ends_before_reply(paths, tmp_path, monkeypatch, change, operation):
    moment = SimpleNamespace(now=NINE)
    with endpoints(paths, moment, monkeypatch) as t:
        session = scanned(t)
        approve_migrated(t, session)
        sync(t, grant(t, "grok_file", deliver(tmp_path / "日报.md", B)))
        moment.now = NOON
        assert t.state.scheduler.publish() == 1
        assert send(t, session, cutoff=NOON)["news_total"] == 1
        entered, release = Event(), Event()
        stage = "reading" if operation == "read" else "encrypted_response"
        original = getattr(phones, stage)

        def paused(*args, **kwargs):
            result = original(*args, **kwargs)
            entered.set()
            assert release.wait(5)
            return result

        monkeypatch.setattr(phones, stage, paused)
        params = {"cutoff": NOON} if operation == "read" else {}
        with ThreadPoolExecutor(max_workers=1) as pool:
            response = pool.submit(
                t.phone.post, PREFIX + "reading", json=packet(session, operation, **params)
            )
            try:
                assert entered.wait(5)
                if change == "revoked":
                    call(t, "phones/" + session.id, "DELETE", confirm=True)
                else:
                    moment.now = NINE + phones.DEVICE_MS
                assert call(t, "phones")["devices"][0]["state"] == change
            finally:
                release.set()
            reply = response.result(timeout=5)
        assert reply.status_code == 401
        assert set(reply.json()) == {"error"}
        assert reply.json()["error"]["code"] == "reader_denied"
        send(t, session, status=401, cutoff=NOON)
