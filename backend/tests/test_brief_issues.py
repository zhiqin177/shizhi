"""Boundary, catch-up, privacy and correction tests. The clock is virtual, never the Mac clock."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from types import SimpleNamespace

import pytest
from conftest import FakeAccounts, open_client, sign_in
from library_support import call, consent, project
from sqlalchemy import func, literal_column, select

from app.core.config import OWNER
from app.main import create_app
from app.models.briefs import BriefClock, Issue, IssueLine
from app.models.library import Edition, Entry, Origin, ProjectEvent, Source, SyncRun
from app.models.tables import Job
from app.repositories.owned import writing
from app.services import briefs, library
from app.services.research import SHANGHAI

MINUTE = 60_000
HOUR = 60 * MINUTE
DAY = 24 * HOUR
NOON = int(datetime(2026, 12, 31, 12, tzinfo=SHANGHAI).timestamp() * 1000)
EVENING = NOON + 6 * HOUR
PREVIOUS = NOON - 18 * HOUR


@pytest.fixture
def timeline(paths):
    test = SimpleNamespace(now=NOON - HOUR, paths=paths)
    app = create_app(
        paths,
        clock=lambda: test.now,
        accounts=FakeAccounts(),
        generate=lambda *_: pytest.fail("unexpected generation"),
    )
    with open_client(app) as client:
        sign_in(client)
        test.state = app.state
        test.client = client
        yield test


def add(state, title, when, received=None, *, owner=OWNER, text=None):
    received = when if received is None else received
    with writing(state.db) as db:
        result, row = library.put_report(
            db, owner, title + ".md", text or "摘录 · " + title, 123, stamp=when
        )
        assert result == "added"
        row.created_at = row.updated_at = received
        for model in (Origin, Edition):
            db.scalar(select(model).where(model.entry_id == row.id)).created_at = received
        return row.id


def publish(test, now):
    test.now = now
    return test.state.scheduler.publish()


def titles(test, cutoff=None):
    params = {"cutoff": cutoff} if cutoff else {}
    return [row["title"] for row in call(test, "briefs", **params)["items"]]


@pytest.mark.parametrize(
    "stamp,prior,following",
    [
        (PREVIOUS - 1, NOON - DAY, PREVIOUS),
        (PREVIOUS, PREVIOUS, NOON),
        (NOON - MINUTE, PREVIOUS, NOON),
        (NOON - 1, PREVIOUS, NOON),
        (NOON, NOON, EVENING),
        (NOON + 1, NOON, EVENING),
        (EVENING - 1, NOON, EVENING),
        (EVENING, EVENING, NOON + DAY),
        (EVENING + 1, EVENING, NOON + DAY),
        (NOON + DAY - 1, EVENING, NOON + DAY),
        (NOON + DAY, NOON + DAY, EVENING + DAY),
    ],
)
def test_shanghai_half_open_calendar(stamp, prior, following):
    assert briefs.boundary(stamp) == prior
    assert briefs.boundary(stamp, following=True) == following


def test_rollover_publication_late_and_empty(timeline):
    t = timeline
    add(t.state, "早上", NOON - MINUTE)
    add(t.state, "中午", NOON)
    add(t.state, "傍晚", EVENING)
    add(t.state, "当天迟到", NOON - 10 * MINUTE, NOON + 5 * MINUTE)
    add(t.state, "次日迟到", NOON - 100 * MINUTE, EVENING)
    add(t.state, "其他归属", NOON - 2 * MINUTE, owner="other")
    t.now = NOON - 1
    assert titles(t) == ["早上"]
    t.now = NOON
    assert call(t, "briefs")["generating"]
    assert titles(t) == ["中午"]
    assert publish(t, NOON) == 1
    assert not call(t, "briefs")["generating"]
    assert titles(t, NOON) == ["早上"]
    assert publish(t, EVENING) == 1
    assert titles(t, EVENING) == ["当天迟到", "中午"]
    item = call(t, "briefs", cutoff=EVENING)["items"][0]
    assert (
        item["late"]
        and item["published_at"] == NOON - 10 * MINUTE
        and item["received_at"] == NOON + 5 * MINUTE
    )
    assert set(titles(t)) == {"傍晚", "次日迟到"}
    assert publish(t, NOON + DAY) == 1
    assert set(titles(t, NOON + DAY)) == {"傍晚", "次日迟到"}
    assert not titles(t)
    assert publish(t, EVENING + DAY) == 1
    assert not titles(t, EVENING + DAY)
    assert publish(t, EVENING + DAY + 1) == 0
    assert publish(t, NOON) == 0
    with t.state.db() as db:
        assert db.scalar(select(func.count()).select_from(Issue)) == 4
        assert db.scalar(select(func.count()).select_from(IssueLine)) == 5


def test_project_snapshot_is_by_confirmation_time_not_current_state(timeline):
    t = timeline
    first = project(t, name="本人跟进", due="2026-12-25", next_step="保持原计划")
    project(t, name="未选择", follow=False)
    second = call(
        t, "projects/" + first["id"], "PATCH", **consent(first), progress={"due": "2026-12-27"}
    )
    call(t, "projects/" + first["id"], "PATCH", **consent(second), state="paused")
    with writing(t.state.db) as db:
        rows = list(
            db.scalars(
                select(ProjectEvent)
                .where(ProjectEvent.project_id == first["id"])
                .order_by(literal_column("rowid"))
            )
        )
        for event, at in zip(rows, [NOON, NOON + 1, EVENING + 1], strict=True):
            event.created_at = at
    assert publish(t, EVENING + HOUR) == 2
    midday = call(t, "briefs", cutoff=NOON)
    evening = call(t, "briefs", cutoff=EVENING)
    assert [r["due"] for r in midday["actions"]] == ["2026-12-25"]
    assert [r["due"] for r in evening["actions"]] == ["2026-12-27"]
    assert not call(t, "briefs")["actions"]
    assert midday["issue"]["catch_up"] and evening["issue"]["created_at"] == EVENING + HOUR


def test_restart_resumes_each_missing_issue_from_durable_cursor(paths):
    def make(at):
        return create_app(paths, accounts=FakeAccounts(), clock=lambda: at)

    with open_client(make(NOON - HOUR)) as client:
        add(client.app.state, "重启读回", NOON - 1000)
    for _ in range(2):
        with open_client(make(EVENING + DAY + MINUTE)) as client:
            sign_in(client)
            t = SimpleNamespace(client=client)
            data = call(t, "briefs")
            assert len(data["history"]) == 4
            assert [i["cutoff"] for i in data["history"]] == [EVENING + DAY, NOON + DAY, EVENING, NOON]
            assert all(i["catch_up"] for i in data["history"])
            assert titles(t, NOON) == ["重启读回"]
            assert client.app.state.scheduler.publish() == 0


def test_failure_rolls_back_and_competing_recoveries_do_not_duplicate(timeline, monkeypatch):
    t = timeline
    add(t.state, "重试一次", NOON - 1)
    old = briefs.write_issue

    def fail(*args):
        old(*args)
        raise RuntimeError("simulated transaction failure")

    with monkeypatch.context() as isolated:
        isolated.setattr(briefs, "write_issue", fail)
        with pytest.raises(RuntimeError):
            publish(t, NOON)
    with t.state.db() as db:
        assert db.scalar(select(BriefClock.next_at)) == NOON
        assert db.scalar(select(func.count()).select_from(Issue)) == 0
    t.now = EVENING + DAY
    with ThreadPoolExecutor(6) as workers:
        results = list(workers.map(lambda _: t.state.scheduler.publish(), range(6)))
    assert sum(results) == 4
    assert titles(t, NOON) == ["重试一次"]


def test_history_and_content_pages_do_not_write(timeline):
    t = timeline
    for index in range(24):
        add(t.state, f"采集{index}", NOON - 100 - index)
    assert publish(t, EVENING + DAY * 10) == 16
    assert call(t, "briefs")["generating"]
    assert t.state.scheduler.publish() == 6
    earlier = call(t, "briefs")
    assert len(earlier["history"]) == 14 and earlier["more_history"]
    more = call(t, "briefs", before=earlier["history"][-1]["cutoff"])
    assert len(more["history"]) == 8 and not more["more_history"]
    assert more["history"][-1]["cutoff"] == NOON
    results = []
    for offset in (0, 20):
        page = call(t, "briefs", cutoff=NOON, offset=offset)
        assert page["total"] == 24
        results.extend(row["title"] for row in page["items"])
    assert results == [f"采集{i}" for i in range(24)]

    def counts():
        with t.state.db() as db:
            return [
                db.scalar(select(func.count()).select_from(model))
                for model in (Issue, IssueLine, SyncRun, Job)
            ]

    before = counts()
    for _ in range(2):
        call(t, "briefs")
        call(t, "briefs", cutoff=NOON)
    assert counts() == before == [22, 24, 0, 0]
    assert t.state.accounts.calls == 0


def test_revision_and_removal_never_expose_stale_archive_text(timeline):
    t = timeline
    key = add(t.state, "受控示例", NOON - 1000, text="旧版抽取，不能继续显示")
    publish(t, NOON)
    assert "旧版抽取" in call(t, "briefs", cutoff=NOON)["items"][0]["excerpt"]
    record = call(t, "library/" + key)
    corrected = call(t, "library/" + key, "PATCH", **consent(record), body="新的项目研究结论")
    with writing(t.state.db) as db:
        db.scalar(select(Edition).where(Edition.reason == "manual")).created_at = NOON + 1000
    assert publish(t, EVENING) == 1
    old = call(t, "briefs", cutoff=NOON)
    assert old["items"][0]["state"] == "corrected" and "旧版抽取" not in str(old)
    new = call(t, "briefs", cutoff=EVENING)
    assert new["items"][0]["excerpt"] == "新的项目研究结论"
    assert new["items"][0]["revision"] == "manual"
    call(t, "library/" + key, "DELETE", **consent(corrected))
    for at in (NOON, EVENING):
        data = call(t, "briefs", cutoff=at)
        assert data["items"][0]["state"] == "withdrawn"
        assert all(text not in str(data) for text in ["受控示例", "旧版抽取", "新的项目研究结论", key])
    with t.state.db() as db:
        assert not db.scalar(select(Entry.id))
        assert not db.scalar(select(Edition.id))
        assert not db.scalar(select(IssueLine.edition_id))


def test_duplicate_import_and_favourite_do_not_republish(timeline):
    t = timeline
    key = add(t.state, "原记录", NOON - 1)
    assert publish(t, NOON) == 1
    entry = call(t, "library/" + key)
    call(t, "library/" + key, "PATCH", **consent(entry), favorite=True)
    with writing(t.state.db) as db:
        result, row = library.put_report(db, OWNER, "另一份.md", "摘录 · 原记录", 23, stamp=NOON + 10)
        assert result == "duplicates" and row.id == key
    publish(t, EVENING)
    assert titles(t, NOON) == ["原记录"] and titles(t, EVENING) == []


def test_pending_cutoff_never_mutates_on_get(timeline):
    t = timeline
    t.now = NOON
    for _ in range(3):
        assert call(t, "briefs")["generating"]
        call(t, "briefs", status=404, cutoff=NOON)
    assert t.state.scheduler.publish() == 1
    assert call(t, "briefs")["latest"]["cutoff"] == NOON
    assert call(t, "briefs")["total"] == 0


@pytest.mark.parametrize(
    "params", [{"offset": -1}, {"cutoff": -1}, {"before": "not-a-time"}, {"offset": 10**20}]
)
def test_invalid_queries(timeline, params):
    call(timeline, "briefs", status=422, **params)


def test_last_good_sync_is_separate_from_latest_incomplete(timeline):
    t = timeline
    with writing(t.state.db) as db:
        source = Source(
            owner_id=OWNER,
            kind="reports",
            identity="sample",
            label="个人路径不外显",
            location="/private/abc",
        )
        db.add(source)
        db.flush()
        for index, state in enumerate(("done", "partial", "done")):
            at = NOON + (index - 2) * MINUTE + 1
            db.add(
                SyncRun(
                    owner_id=OWNER,
                    source_id=source.id,
                    source_version=1,
                    created_at=at,
                    state=state,
                    finished_at=at + 1000,
                )
            )
    publish(t, EVENING)
    previous = call(t, "briefs", cutoff=NOON)
    assert previous["synced_at"] == NOON - 2 * MINUTE + 1001 and previous["incomplete"] == 1
    assert previous["last_success"] == NOON + 1001 and "/private" not in str(previous)
    assert call(t, "briefs", cutoff=EVENING)["incomplete"] == 0


def test_upgrade_with_older_material_starts_at_local_arrival(paths):
    from app.core.config import Config
    from app.repositories.database import database

    Config(paths)
    with database(paths.data) as factory:
        add(SimpleNamespace(db=factory), "旧资料刚到", NOON - 900 * DAY, NOON - 1)
    with open_client(create_app(paths, clock=lambda: EVENING + 1, accounts=FakeAccounts())) as client:
        sign_in(client)
        t = SimpleNamespace(client=client)
        data = call(t, "briefs", cutoff=NOON)
        assert len(data["history"]) == 2
        assert data["items"][0]["late"] and not titles(t, EVENING)
