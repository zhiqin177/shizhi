"""One-time calendar ranges. Only synthetic sources, sessions and reports."""

import json
import os
import sqlite3
from contextlib import closing
from copy import deepcopy
from types import SimpleNamespace

import pytest
from alembic.config import Config as AlembicConfig
from library_support import (
    answer_message,
    call,
    consent,
    grant,
    project,
    sync,
    user_message,
    wait,
    write_export,
)
from sqlalchemy import URL, create_engine, select, text
from test_app_discovery import ANSWER, QUESTION, allow, choice, sandbox, signed, turns
from test_collection import THREE, change, create, isolated, run_count
from test_first_use import MANUAL, native
from test_grok_daily import DAY, NINE, A, deliver
from test_native_deliveries import direct, fixture_blob
from test_research import make_orca

from alembic import command
from app.core.config import BACKEND, OWNER, Config
from app.core.errors import AppError
from app.models.library import Source, SyncRun
from app.repositories.database import database
from app.repositories.owned import writing
from app.schemas.intake import IntakeChoice
from app.services import scheduler
from app.tools import conversations, daily

WEEK = {"mode": "last_7_days", "anchor_date": "2026-12-31"}
MONTH = {"mode": "last_30_days", "anchor_date": "2026-12-31"}
ALL = {"mode": "all"}
FIRST = NINE - 9 * 3_600_000  # midnight in Shanghai


def between(start, end):
    return {"mode": "custom", "start_date": start, "end_date": end}


def run(t, source, window, status=202):
    task = call(
        t, "sources/" + source["id"] + "/sync", "POST", status, window=window, **consent(source)
    )
    if status != 202:
        return task["error"]
    return wait(t, task)


def connect_once(t, view, window, *choices, status=201):
    return call(
        t,
        "discovery/connect",
        "POST",
        status,
        run_once=True,
        choices=list(choices),
        window=window,
        **consent(view),
    )


def delivery(stamp, n, *, day=None):
    title = day or daily.day(stamp)
    return direct(
        f"# 虚构 AI 日报 · {title}\n- 【产品方法】虚构实测第 {n} 项｜第 {n} 项数据用于课堂练习。｜https://example.com/test{n}",
        id=f"delivery-{n}",
        requestId=f"job-{n}",
        timestampMs=stamp,
        seq=n,
    )


def issues(folder):
    entries = [
        delivery(stamp, i)
        for i, stamp in enumerate(
            [
                FIRST - 30 * DAY,
                FIRST - 29 * DAY,
                FIRST - 6 * DAY - 1,
                FIRST - 6 * DAY,
                FIRST - 1,
                FIRST + 1,
                NINE + 1,
                FIRST + DAY,
            ],
            1,
        )
    ]
    entries.append(direct("虚构的一般聊天，不应收进日报。", id="non-news"))
    return fixture_blob(folder, "range", {"entries": entries})


def ordinary_state(t, source):
    with t.state.db() as db:
        r = db.get(Source, source["id"])
        return deepcopy(
            (
                r.version,
                r.checkpoint,
                r.automatic,
                r.enabled,
                r.collection_schedule,
                r.next_collection_at,
                r.last_attempt,
                r.last_success,
            )
        )


def test_first_use_then_expand_same_cache_and_replay(paths, tmp_path, monkeypatch):
    issues(tmp_path)
    monkeypatch.setattr(conversations, "local_location", lambda kind: tmp_path)
    with signed(sandbox(paths, lambda _: ({"grok": "Grok Bot"}, False))) as t:
        monkeypatch.setattr(t.state.scheduler, "clock", lambda: NINE)
        first = connect_once(t, allow(t), WEEK, native("grok"))["sources"][0]
        assert not first["automatic"] and first["schedule"] == {"mode": "manual"}
        j = wait(t, first["recent"])
        assert j["state"] == "done" and j["stats"]["added"] == 3
        assert j["window"]["start_date"] == "2026-12-25"
        assert j["window"]["end_date"] == "2026-12-31"
        saved = ordinary_state(t, first)
        j = run(t, first, MONTH)
        assert j["state"] == "done" and j["stats"]["added"] == 2 and j["stats"]["duplicates"] == 3
        assert j["window"]["start_date"] == "2026-12-02"
        j = run(t, first, ALL)
        assert j["stats"]["added"] == 1 and j["stats"]["duplicates"] == 5
        assert run(t, first, ALL)["stats"]["added"] == 0
        assert ordinary_state(t, first) == saved
        assert call(t, "library")["total"] == 6
        assert call(t, "library", q="一般聊天")["total"] == 0


def test_legacy_grant_and_custom_days(t, monkeypatch):
    t.now = NINE
    issues(t.folder)
    monkeypatch.setattr(conversations, "local_location", lambda kind: t.folder)
    s = grant(t, "grok_daily")
    normal = sync(t, s)
    # Existing clients keep the original five-minute clock-skew tolerance.
    assert normal["added"] == 2
    before = ordinary_state(t, s)
    r = run(t, s, between("2026-12-24", "2026-12-25"))
    assert r["stats"]["added"] == 2 and r["stats"]["duplicates"] == 0
    assert before == ordinary_state(t, s)
    assert run(t, s, between("2026-12-30", "2026-12-30"))["stats"]["added"] == 1
    assert before == ordinary_state(t, s)


@pytest.fixture
def intake_client(paths, tmp_path, monkeypatch):
    def forbidden(*args):
        pytest.fail("a manual export may not initiate an installation scan")

    with signed(sandbox(paths, forbidden)) as session:
        session.now = NINE
        session.folder = tmp_path / "exports"
        session.folder.mkdir()
        monkeypatch.setattr(session.state.scheduler, "clock", lambda: session.now)
        yield session


@pytest.mark.parametrize(
    "bad",
    [
        None,
        {},
        True,
        7,
        {"mode": "7"},
        {"mode": "last_14_days"},
        {"mode": "all", "anchor_date": None},
        {"mode": "custom"},
        {"mode": "custom", "start_date": "2026-12-25"},
        {"mode": "custom", "end_date": "2026-12-25"},
        dict(WEEK, start_date="2026-11-01"),
        dict(ALL, as_of=NINE),
        dict(ALL, timezone="UTC"),
        between("2026-12-29", "2026-12-28"),
        between("20261201", "2026-12-01"),
        between("2026-02-29", "2026-12-31"),
        between(None, "2026-12-31"),
        between(0, 1),
        between("2026-12-31T00:00:00Z", "2026-12-31"),
        between("2026-12-31", "2027-01-01"),
    ],
)
def test_bad_selection_cannot_create_any_grant_or_read(intake_client, bad, monkeypatch):
    t = intake_client
    monkeypatch.setattr(t.state.scheduler, "dispatch", lambda *_: pytest.fail("premature dispatch"))
    view = call(t, "discovery")
    file = write_export(t.folder / "导出.json", turns())
    connect_once(t, view, bad, choice(file, "other", name="虚构应用", schedule=MANUAL), status=422)
    assert call(t, "sources") == [] and call(t, "discovery") == view and not run_count(t)


def test_explicit_choice_must_not_enable_automatic_or_bypass_confirmation(intake_client):
    t = intake_client
    src = grant(t, "grok_folder", t.folder)
    path = "sources/" + src["id"] + "/sync"
    for v in (False, 1, "true", None):
        assert call(t, path, "POST", 422, version=src["version"], window=WEEK, confirm=v)["error"]
    assert call(t, path, "POST", 422, window=None, **consent(src))["error"]
    assert run(t, src, dict(WEEK, anchor_date="2026-12-30"), 409)["code"] == "date_changed"
    assert run(t, src, between("2027-01-01", "2027-01-02"), 422)["code"] == "invalid_date"
    a = choice(t.folder / "x.json", "other", name="虚构应用", schedule={"mode": "interval", "hours": 6})
    v = call(t, "discovery")
    for one in (True, False):
        call(t, "discovery/connect", "POST", 422, **consent(v), choices=[a], run_once=one, window=WEEK)
    with pytest.raises(AppError) as exc:
        t.state.scheduler.queue(
            OWNER, src["id"], src["version"], window=IntakeChoice(**WEEK), automatic=True
        )
    assert exc.value.code in ("paused", "invalid_schedule")
    assert not run_count(t) and not call(t, "sources")[0]["automatic"]


def test_calendar_rollover_and_leap_year(t):
    src = grant(t, "grok_folder", t.folder)
    t.now = FIRST + DAY
    assert run(t, src, WEEK, 409)["code"] == "date_changed"
    r = run(t, src, {"mode": "last_7_days"})
    assert r["state"] == "done" and not r["stats"]["issues"]
    assert r["window"]["start_date"] == "2026-12-26" and r["window"]["end_date"] == "2027-01-01"
    assert r["window"]["timezone"] == "Asia/Shanghai"
    assert run(t, src, between("2024-02-29", "2024-02-29"))["state"] == "done"


def test_pause_limits_all_and_narrow_backfill(t, monkeypatch):
    issues(t.folder)
    monkeypatch.setattr(conversations, "local_location", lambda kind: t.folder)
    src = grant(t, "grok_daily")
    paused = change(t, src, enabled=False)
    assert run(t, src, WEEK, 409)["code"] == "stale_version"
    assert run(t, paused, ALL, 409)["code"] == "paused"
    reopened = change(t, paused, enabled=True, automatic=False)
    assert run(t, reopened, between("2026-12-01", "2026-12-30"), 409)["code"] == "outside_grant"
    j = run(t, reopened, ALL)
    assert j["window"]["limited_by_grant"] and j["window"]["start_date"] == "2026-12-31"
    assert j["stats"]["added"] == 1 and call(t, "library")["total"] == 1
    assert run(t, reopened, MONTH)["stats"]["duplicates"] == 1


def test_pause_during_window_read_blocks_writes(t, monkeypatch):
    src = grant(t, "grok_file", deliver(t.folder / "虚构日报.md", A, at=FIRST - DAY))
    original = daily.read_bytes

    def interrupt(*args):
        data = original(*args)
        change(t, src, enabled=False)
        return data

    monkeypatch.setattr(daily, "read_bytes", interrupt)
    assert run(t, src, ALL)["state"] == "paused"
    t.state.scheduler.pool.shutdown(wait=True)
    assert not call(t, "library")["total"] and not call(t, "news")["total"]


def test_retained_deletions_and_precise_cutoff(t, monkeypatch):
    t.now = NINE
    fixture_blob(
        t.folder,
        "bounds",
        {
            "entries": [
                delivery(NINE, 1),
                delivery(NINE + 1, 2),
                delivery(NINE + 1, 3, day="2026-12-29"),
            ]
        },
    )
    monkeypatch.setattr(conversations, "local_location", lambda kind: t.folder)
    src = grant(t, "grok_daily")
    j = run(t, src, WEEK)
    assert j["window"]["as_of"] == NINE and j["stats"]["added"] == 1
    row = call(t, "library")["items"][0]
    assert call(t, "library/" + row["id"], "DELETE", **consent(row))["removed"]
    assert run(t, src, ALL)["stats"]["removed"] == 1
    assert call(t, "library")["total"] == 0
    t.now += 1
    assert run(t, src, ALL)["stats"]["added"] == 2
    assert call(t, "library")["total"] == 2


def test_partial_unchanged_files_resume_on_same_range_only(t, monkeypatch):
    monkeypatch.setattr(conversations, "local_location", lambda kind: t.folder)
    monkeypatch.setattr(conversations, "PER_SYNC", 1)
    for i in range(3):
        fixture_blob(
            t.folder, "bounded" + str(i), {"entries": [delivery(FIRST - (i + 1) * DAY, 10 + i)]}
        )
    src = grant(t, "grok_daily")
    stable = ordinary_state(t, src)
    assert run(t, src, WEEK)["state"] == "partial"
    jobs = [run(t, src, MONTH) for _ in range(3)]
    assert [j["state"] for j in jobs] == ["partial", "partial", "done"]
    assert [j["window"]["resumed"] for j in jobs] == [False, True, True]
    assert sum(j["stats"]["checked"] for j in jobs) == 3
    assert call(t, "library")["total"] == 3 and stable == ordinary_state(t, src)
    with t.state.db() as db:
        assert all(row.intake_cursor is None for row in db.scalars(select(SyncRun)))


def test_automatic_schedule_and_cursor_survive_history_read(t):
    src = create(t, THREE)
    stable = ordinary_state(t, src)
    assert run(t, src, ALL)["state"] == "done"
    assert stable == ordinary_state(t, src)
    t.now = src["next_collection_at"]
    t.state.scheduler.check_due()
    job = wait(t, call(t, "sources")[0]["recent"])
    assert "window" not in job and job["created_at"] == t.now
    assert call(t, "sources")[0]["next_collection_at"] > t.now


def test_files_use_mtime_skip_unselected_bytes(t, monkeypatch):
    for i, stamp in enumerate([FIRST - 7 * DAY, FIRST - 6 * DAY, FIRST + 5000, NINE + 1]):
        f = t.folder / f"虚构访谈{i}.md"
        f.write_text(f"# 虚构访谈 {i}\n通过测试的样本有 {i} 份。")
        os.utime(f, ns=(stamp * 1000000, stamp * 1000000))
    read = []
    original = scheduler.read_bytes

    def observe(file, *args):
        read.append(file.name)
        return original(file, *args)

    monkeypatch.setattr(scheduler, "read_bytes", observe)
    src = grant(t, "reports", t.folder)
    j = run(t, src, WEEK)
    assert sorted(read) == ["虚构访谈1.md", "虚构访谈2.md"]
    assert j["stats"]["added"] == 2 and j["window"]["outside"] == 2
    assert run(t, src, ALL)["stats"]["added"] == 1


def test_qa_uses_question_clock_and_never_leaks_out_of_window_answer(t):
    t.now = NINE
    path = write_export(
        t.folder / "导出.json",
        [
            user_message("什么是检索增强生成？", "q1", timestamp=FIRST - 6 * DAY),
            answer_message(ANSWER, "q1", timestamp=NINE + 1),
            user_message("对话检索如何衡量正确率？", "q2", timestamp=FIRST - 7 * DAY),
            answer_message("用人工标注的基准答案逐项核对。", "q2", timestamp=FIRST - 5 * DAY),
            user_message("向量排序的召回率如何计算？", "q3"),
            answer_message("检查召回条目在相关资料中的占比。", "q3"),
            user_message("向量索引的作用是什么？", "q4", timestamp=FIRST),
            answer_message("索引可以减少相似度计算的次数。", "q4", timestamp=NINE),
        ],
    )
    src = grant(t, "orca_export", path)
    j = run(t, src, WEEK)
    assert j["stats"]["added"] == 2 and j["stats"]["missing"] == 1
    assert j["window"]["undated"] == 1 and j["window"]["outside"] == 1
    assert j["window"]["answers_withheld"] == 1
    assert not call(t, "library", q="人工标注")["total"]
    assert not call(t, "library", q="召回条目")["total"]
    assert not call(t, "library", q="支持材料")["total"]
    assert call(t, "library", q="相似度")["total"] == 1
    t.now = NINE + 1
    assert run(t, src, ALL)["stats"]["added"] == 2
    assert call(t, "library")["total"] == 4
    assert call(t, "library", q="支持材料")["total"] == 1
    assert run(t, src, between("2026-12-25", "2026-12-25"))["stats"]["ignored"] == 1
    assert call(t, "library", q="支持材料")["total"] == 1


def test_manual_export_no_scan_and_ordinary_sync_never_widens_initial_selection(intake_client):
    t = intake_client
    v = call(t, "discovery")
    file = t.folder / "导出.json"
    rows = [
        {"role": "user", "content": QUESTION, "timestamp": FIRST - 8 * DAY},
        {"role": "assistant", "content": ANSWER, "timestamp": FIRST - 8 * DAY + 50},
    ]
    write_export(file, rows)
    j = connect_once(t, v, WEEK, choice(file, "other", name="虚构工作台", schedule=MANUAL))["sources"][
        0
    ]
    assert wait(t, j["recent"])["stats"]["added"] == 0
    assert not call(t, "discovery")["scan_enabled"]
    rows.extend(
        [
            {"role": "user", "content": "长文怎样分段更容易阅读？", "timestamp": NINE + 1},
            {
                "role": "assistant",
                "content": "优先按主题变化分段，每段说清一个主题。",
                "timestamp": NINE + 2,
            },
        ]
    )
    write_export(file, rows)
    t.now = NINE + 1000
    assert sync(t, j)["added"] == 1
    assert call(t, "library", q="检索增强")["total"] == 0
    assert run(t, j, MONTH)["stats"]["added"] == 1
    assert call(t, "library")["total"] == 2


def test_new_source_batch_shares_one_anchor_and_can_fail_atomically(paths, tmp_path, monkeypatch):
    issues(tmp_path)
    monkeypatch.setattr(conversations, "local_location", lambda _: tmp_path)
    with signed(sandbox(paths, lambda _: ({"grok": "Grok Bot", "kimi": "Kimi"}, False))) as t:
        v = allow(t)
        monkeypatch.setattr(t.state.scheduler, "clock", lambda: FIRST + DAY - 1)
        p = write_export(tmp_path / "导出.json", [dict(row, timestamp=NINE) for row in turns()])
        a = choice(p, schedule=MANUAL)
        assert (
            connect_once(t, v, between("2026-01-01", "2027-01-01"), native("grok"), a, status=422)[
                "error"
            ]["code"]
            == "invalid_date"
        )
        assert not call(t, "sources") and not run_count(t) and call(t, "discovery") == v
        batch = connect_once(t, v, WEEK, native("grok"), a)["sources"]
        jobs = [wait(t, s["recent"]) for s in batch]
        assert [j["stats"]["added"] for j in jobs] == [4, 1]
        assert {j["window"]["as_of"] for j in jobs} == {FIRST + DAY - 1}
        assert all(j["state"] == "done" for j in jobs)
        assert all(not s["automatic"] and s["next_collection_at"] is None for s in batch)


def test_owner_and_supported_source_required(t, monkeypatch):
    f = t.folder / "进度.md"
    f.write_text("# 虚构校验\n## 当前阶段\n- 进度：待核对")
    card = project(t, "虚构校验")
    src = grant(t, "progress_file", f, card["id"])
    monkeypatch.setattr(t.state.scheduler, "dispatch", lambda *_: pytest.fail("out-of-scope read"))
    assert run(t, src, ALL, 422)["code"] == "invalid_scope"
    with pytest.raises(AppError) as exc:
        t.state.scheduler.queue(
            "another-fixture", src["id"], src["version"], window=IntakeChoice(**ALL)
        )
    assert exc.value.code == "not_found"
    assert not run_count(t)
    assert run(t, grant(t, "grok"), ALL, 422)["code"] == "invalid_scope"


def test_native_db_uses_message_not_session_or_file_date(t, monkeypatch):
    path = make_orca(t.folder / "虚构会话.sqlite")
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("UPDATE messages SET ts=?+id WHERE id BETWEEN 1 AND 2", (FIRST,))
        conn.execute("UPDATE messages SET ts=?+id WHERE id>2", (FIRST - 7 * DAY,))
    monkeypatch.setattr(conversations, "local_location", lambda kind: path)
    monkeypatch.setattr(conversations, "require_orca_index", lambda: False)
    src = grant(t, "orca")
    before = path.read_bytes()
    assert run(t, src, WEEK)["stats"]["added"] == 1
    assert call(t, "library", q="书挡")["total"] == 1
    assert not call(t, "library", q="语音")["total"]
    assert run(t, src, MONTH)["stats"]["added"] == 1
    assert call(t, "library", q="语音")["total"] == 1
    assert path.read_bytes() == before


def test_backfill_keeps_favorite_manual_title_and_project_inventory_out(t):
    inventory = [
        {
            "folder": "虚构目录",
            "files": [{"path": "虚构目录/src/main.ts", "kind": "source", "bytes": 32}],
        }
    ]
    f = write_export(
        t.folder / "记录.json",
        [user_message(QUESTION, timestamp=FIRST), answer_message(ANSWER, timestamp=FIRST + 50)],
        inventory=inventory,
    )
    src = grant(t, "orca_export", f)
    assert run(t, src, WEEK)["stats"]["added"] == 1
    record = call(t, "library")["items"][0]
    path = "library/" + record["id"]
    edited = call(t, path, "PATCH", title="虚构的本人校对标题", favorite=True, **consent(record))
    assert run(t, src, MONTH)["stats"]["duplicates"] == 1
    after = call(t, path)
    assert after["id"] == record["id"] and after["favorite"] and after["title"] == edited["title"]
    assert after["versions"] == edited["versions"] and not call(t, "projects")["projects"]


def test_interrupted_window_survives_restart_without_automatic_retry(paths, tmp_path):
    clock = SimpleNamespace(now=NINE, folder=tmp_path / "仅供测试")
    clock.folder.mkdir()
    deliver(clock.folder / "示例日报.md", A, at=NINE - 3 * DAY)
    with isolated(paths, clock) as t:
        src = create(t, THREE)
        prior = ordinary_state(t, src)
        with writing(t.state.db) as db:
            job = t.state.scheduler.prepare(
                db, OWNER, src["id"], src["version"], window=IntakeChoice(**WEEK)
            )
            assert job.state == "queued" and job.window.as_of == NINE
        assert run(t, src, ALL, 409)["code"] == "already_syncing"
    clock.now += 60000
    with isolated(paths, clock) as t:
        previous = call(t, "sources")[0]["recent"]
        assert previous["state"] == "interrupted" and previous["window"]["as_of"] == NINE
        assert previous["window"]["start_date"] == "2026-12-25"
        assert not call(t, "library")["total"] and run_count(t) == 1
        assert ordinary_state(t, src) == prior
        assert run(t, src, WEEK)["stats"]["added"] == 1
    with isolated(paths, clock) as t:
        assert run_count(t) == 2 and call(t, "library")["total"] == 1
        assert ordinary_state(t, src) == prior
        assert call(t, "sources")[0]["recent"]["window"]["as_of"] == NINE + 60000


def test_real_scan_cap_continues_across_reopen_without_mixing_windows(paths, tmp_path, monkeypatch):
    clock = SimpleNamespace(now=NINE, folder=tmp_path / "示例日报")
    clock.folder.mkdir()
    monkeypatch.setattr(conversations, "local_location", lambda kind: clock.folder)
    limit = conversations.PER_SYNC
    for n in range(1, limit + 3):
        fixture_blob(clock.folder, "batch" + str(n), {"entries": [delivery(NINE - n * 1000, n)]})
    with isolated(paths, clock) as t:
        src = grant(t, "grok_daily")
        first = run(t, src, WEEK)
        assert first["state"] == "partial" and first["stats"]["checked"] == limit
        assert first["stats"]["added"] == limit
        with t.state.db() as db:
            raw = db.get(SyncRun, first["id"]).intake_cursor
            assert raw and "虚构" not in json.dumps(raw, ensure_ascii=False)
    clock.now += 20000
    with isolated(paths, clock) as t:
        assert call(t, "library")["total"] == limit
        assert run_count(t) == 1
        resumed = run(t, src, WEEK)
        assert resumed["state"] == "done" and resumed["window"]["resumed"]
        assert resumed["window"]["as_of"] == NINE
        assert resumed["stats"]["checked"] == resumed["stats"]["added"] == 2
        assert call(t, "library")["total"] == limit + 2
        with t.state.db() as db:
            assert all(r.intake_cursor is None for r in db.scalars(select(SyncRun)))


def test_previous_database_with_existing_job_upgrades_and_reopens(paths):
    Config(paths)
    url = URL.create("sqlite", database=str(paths.data / "shizhi.sqlite3"))
    engine = create_engine(url)
    cfg = AlembicConfig()
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    source_id, run_id = "a" * 32, "b" * 32
    try:
        with engine.begin() as db:
            cfg.attributes["connection"] = db
            command.upgrade(cfg, "0027_project_index")
            db.exec_driver_sql(
                "INSERT INTO sources(kind,identity,label,location,enabled,automatic,checkpoint,id,owner_id,created_at,version,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    "grok_daily",
                    "fixture-only",
                    "示例",
                    "",
                    1,
                    0,
                    '{"daily_since":"2026-12-25"}',
                    source_id,
                    OWNER,
                    NINE,
                    3,
                    NINE,
                ),
            )
            db.exec_driver_sql(
                "INSERT INTO sync_runs(source_id,source_version,state,stats,reason,id,owner_id,created_at,finished_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (source_id, 3, "done", '{"checked":2}', "", run_id, OWNER, NINE, NINE + 100),
            )
            original = dict(db.exec_driver_sql("SELECT * FROM sync_runs").mappings().one())
            before = dict(db.exec_driver_sql("SELECT * FROM sources").mappings().one())
    finally:
        engine.dispose()
    for _ in range(2):
        with database(paths.data) as factory, factory() as db:
            assert db.scalar(text("SELECT version_num FROM alembic_version")) == "0029_project_daily"
            migrated = dict(db.execute(text("SELECT * FROM sync_runs")).mappings().one())
            assert migrated == dict(original, intake_window=None, intake_cursor=None)
            assert dict(db.execute(text("SELECT * FROM sources")).mappings().one()) == before
            assert (
                db.scalar(text("PRAGMA integrity_check")) == "ok"
                and not db.execute(text("PRAGMA foreign_key_check")).all()
            )
