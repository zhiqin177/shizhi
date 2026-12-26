"""Only synthetic local exports and a temporary product database. No external clients."""

import json
from types import SimpleNamespace

import pytest
from conftest import FakeAccounts, open_client, sign_in
from library_support import call, consent, grant, sync
from test_grok_daily import DAY, MINUTE, NINE, check

from app.main import create_app
from app.models.library import Source
from app.services import library
from app.services.research import digest
from app.tools import conversations, daily, daily_progress
from app.tools.documents import ReadIssue


def delivery(n, *, total=3, request="demo", at=NINE, caption=None):
    suffix = f"第{n}批" + (f"/共{total}批" if total else "")
    title = f"AI 产品经理日报 {daily.day(at)} · 模型能力与实测 · 快讯 · {suffix}"
    text = caption or f"虚构证据编号{n}"
    return {
        "id": f"{request}-{n}",
        "requestId": request,
        "timestampMs": at,
        "role": "assistant",
        "text": title + "\n" + f"【官方发布】{text}｜可查原文｜https://news.example/{n}",
    }


def write(path, *events):
    path.write_text("\n".join(json.dumps(row, ensure_ascii=False) for row in events))
    return path


def snapshot(t, src):
    with t.state.db() as db:
        return db.get(Source, src["id"]).checkpoint


def test_receipt_bounds_and_renewal_guard_are_independent_of_content(monkeypatch):
    monkeypatch.setattr(daily_progress, "MAX_GROUPS", 2)
    day = daily.day(NINE)
    checkpoint = {}
    old = daily.Report("old", "title", "body", NINE, group="done", part=1, total=1)
    high = daily.Report("high", "title", "body", NINE, group="open", part=10_000)
    tail = daily.Report("tail", "title", "body", NINE, group="other", part=1)
    for report in (old, high, high, tail):
        checkpoint = daily_progress.record(checkpoint, report, day)
    assert set(checkpoint["daily_progress"]) == {"open", "other"}
    assert daily_progress.missing_count(checkpoint, day) == 9_999
    assert len(checkpoint["daily_progress"]["open"]["parts"]) == 2_500
    assert "body" not in json.dumps(checkpoint)
    with pytest.raises(ReadIssue) as exc:
        daily_progress.record(checkpoint, old, day)
    assert exc.value.code == "scan_limit"
    other_day = daily.day(NINE + DAY)
    renewed = {**checkpoint, "daily_since": other_day}
    assert not daily_progress.pending(renewed, other_day)
    assert daily_progress.gaps(renewed, other_day) == []
    assert not daily_progress.allows_late(renewed, high, day)


def test_missing_part_survives_replay_and_reserves_only_existing_retry_slots(t):
    path = write(t.folder / "日报.jsonl", delivery(3), delivery(1), delivery(1))
    src = grant(t, "grok_file", path, automatic=True)
    first = check(t, NINE)
    assert first["state"] == "partial" and first["reason"] == "incomplete"
    assert first["stats"]["missing"] == 1 and first["stats"]["added"] == 2
    (gap,) = daily_progress.gaps(snapshot(t, src), daily.day(t.now))
    assert gap["missing"] == [2] and gap["received"] == 2 and gap["total"] == 3
    assert call(t, "news")["total"] == 2
    assert check(t, NINE + 9 * MINUTE)["id"] == first["id"]
    unchanged = check(t, NINE + 10 * MINUTE)
    assert unchanged["state"] == "partial" and unchanged["stats"]["checked"] == 0
    assert unchanged["stats"]["missing"] == 1
    write(path, delivery(3), delivery(1), delivery(1), delivery(2))
    last = check(t, NINE + 30 * MINUTE)
    assert last["state"] == "done" and last["stats"]["added"] == 1
    assert check(t, NINE + 60 * MINUTE)["id"] == last["id"]
    assert not daily_progress.gaps(snapshot(t, src), daily.day(t.now))
    assert call(t, "news")["total"] == call(t, "library")["total"] == 3
    assert call(t, "news", q="虚构证据编号2")["total"] == 1


def test_late_delivery_only_fills_registered_holes_and_never_changes_watermark(t):
    path = write(t.folder / "日报.jsonl", delivery(3), delivery(1))
    src = grant(t, "grok_file", path, automatic=True)
    assert check(t, NINE)["state"] == "partial"
    current = delivery(1, total=1, at=NINE + DAY, caption="当天的独立快讯")
    write(path, current)
    assert check(t, NINE + DAY)["state"] == "partial"
    write(
        path,
        current,
        delivery(1, caption="过期修订"),
        delivery(2, request="unrelated", caption="其他任务"),
        delivery(2, at=NINE - DAY, caption="未授权的旧日报"),
        delivery(2),
    )
    result = check(t, NINE + DAY + 10 * MINUTE)
    assert result["state"] == "done" and result["stats"]["filtered"] == 3
    assert result["stats"]["added"] == 1
    assert snapshot(t, src)["daily_received"] == daily.day(NINE + DAY)
    assert call(t, "news")["total"] == 4
    for term in ("过期修订", "其他任务", "未授权的旧日报"):
        assert call(t, "news", q=term)["total"] == 0


def test_renewal_drops_old_gap_and_does_not_authorize_backfill(t):
    path = write(t.folder / "日报.jsonl", delivery(1, total=2))
    src = grant(t, "grok_file", path, automatic=True)
    assert check(t, NINE)["state"] == "partial"
    route = "sources/" + src["id"]
    off = call(t, route, "PATCH", enabled=False, automatic=False, **consent(src))
    t.now = NINE + DAY
    call(t, route, "PATCH", enabled=True, automatic=True, **consent(off))
    assert not snapshot(t, src).get("daily_progress")
    write(path, delivery(2, total=2), delivery(1, total=1, at=t.now, caption="恢复后的快讯"))
    result = check(t, t.now)
    assert result["state"] == "done"
    assert result["stats"]["added"] == 1 and result["stats"]["filtered"] == 1
    assert call(t, "news", q="虚构证据编号2")["total"] == 0


def test_unknown_total_is_not_completion_and_inconsistent_total_is_visible(t):
    path = write(t.folder / "日报.jsonl", delivery(1, total=0))
    src = grant(t, "grok_file", path)
    assert sync(t, src, "partial")["missing"] == 0
    (gap,) = daily_progress.gaps(snapshot(t, src), daily.day(t.now))
    assert not gap["total"] and gap["missing"] == [] and not gap["conflict"]
    write(path, delivery(1, total=0), delivery(2, total=2))
    assert not sync(t, src)["issues"]
    write(path, delivery(1, total=0), delivery(2, total=2), delivery(3, total=3))
    assert "incomplete" in sync(t, src, "partial")["issues"]
    (gap,) = daily_progress.gaps(snapshot(t, src), daily.day(t.now))
    assert gap["conflict"]


def test_rejected_events_keep_good_siblings_and_leave_a_visible_gap(t):
    huge = delivery(2, caption="超长资料" + "X" * 120_001)
    invalid = delivery(4, total=3, caption="错误批号")
    path = write(t.folder / "日报.jsonl", delivery(1), huge, invalid, delivery(3))
    src = grant(t, "grok_file", path)
    result = sync(t, src, "partial")
    assert set(result["issues"]) == {"too_large", "daily_format", "incomplete"}
    assert result["failed"] == 2 and result["added"] == 2 and result["missing"] == 1
    assert call(t, "news")["total"] == call(t, "library")["total"] == 2
    assert call(t, "news", q="虚构证据编号3")["total"] == 1
    assert call(t, "news", q="错误批号")["total"] == 0
    assert call(t, "news", q="超长资料")["total"] == 0
    assert "incomplete" in sync(t, src, "partial")["issues"]
    write(path, delivery(1), delivery(2), delivery(3))
    assert not sync(t, src)["issues"]


def test_full_receipt_table_prioritizes_completion_even_when_it_arrives_last(t):
    rows = [
        delivery(1, request=f"r{i}", total=2, caption=f"第{i}组的第一条")
        for i in range(daily_progress.MAX_GROUPS)
    ]
    path = write(t.folder / "日报.jsonl", *rows)
    src = grant(t, "grok_file", path)
    assert sync(t, src, "partial")["missing"] == daily_progress.MAX_GROUPS
    incoming = delivery(1, request="new", total=2, caption="新组第一条")
    end = delivery(2, request="r0", total=2, caption="旧组补齐")
    write(path, incoming, end)
    result = sync(t, src, "partial")
    assert result["issues"] == ["incomplete"]
    assert result["added"] == 2 and result["missing"] == daily_progress.MAX_GROUPS
    for term in ("新组第一条", "旧组补齐"):
        assert call(t, "news", q=term)["total"] == 1
    assert sync(t, src, "partial")["checked"] == 0


def test_full_receipts_replay_blocked_page_without_losing_independent_reports(t, monkeypatch):
    monkeypatch.setattr(daily_progress, "MAX_GROUPS", 1)
    path = write(t.folder / "日报.jsonl", delivery(1, total=2))
    src = grant(t, "grok_file", path)
    assert sync(t, src, "partial")["missing"] == 1
    # The missing delivery is deliberately on a later page, not in the blocked page.
    incoming = delivery(1, request="new", total=1, caption="新组的独立资料")
    plain = [
        {**delivery(1, request=str(i)), "text": f"每日资讯\n【官方发布】普通消息{i}｜正常接收"}
        for i in range(99)
    ]
    write(path, incoming, *plain, delivery(2, total=2, caption="第二页补齐"))
    result = sync(t, src, "partial")
    assert "scan_limit" in result["issues"] and result["added"] == 100
    key = digest("daily", path.name)
    cursor = snapshot(t, src)[key]
    assert cursor["next"] == 101 and int(cursor["retry"], 16) == 1
    assert call(t, "news", q="第二页补齐")["total"] == 1
    assert call(t, "news", q="新组的独立资料")["total"] == 0
    result = sync(t, src)
    assert result["added"] == 1 and result["duplicates"] == 0
    assert snapshot(t, src)[key] == conversations.signature(path)[0]
    assert call(t, "news", q="新组的独立资料")["total"] == 1


@pytest.mark.parametrize("changed", [False, True])
def test_many_reports_resume_only_from_unchanged_file(paths, tmp_path, monkeypatch, changed):
    path = tmp_path / "日报.jsonl"
    rows = [delivery(i, total=205) for i in range(1, 206)]
    write(path, *rows)
    source_key = digest("daily", path.name)
    t = SimpleNamespace(now=NINE)

    def app():
        return open_client(create_app(paths, clock=lambda: t.now, accounts=FakeAccounts()))

    original = library.put_daily
    seen = []

    def stop_mid_page(db, owner, source, report, now):
        seen.append(report.part)
        if report.part == 102:
            raise ReadIssue("interrupted")
        return original(db, owner, source, report, now)

    with app() as client:
        t.client, t.state = client, client.app.state
        sign_in(client)
        src = grant(t, "grok_file", path)
        with monkeypatch.context() as mp:
            mp.setattr(library, "put_daily", stop_mid_page)
            sync(t, src, "interrupted")
        assert seen == list(range(1, 103))
        assert snapshot(t, src)[source_key]["next"] == 100
        assert call(t, "news")["total"] == 100
    if changed:
        rows[0] = delivery(1, total=205, caption="首批已有更正")
        write(path, *rows)
    with app() as client:
        t.client, t.state = client, client.app.state
        sign_in(client)
        stats = sync(t, src)
        assert stats["added"] == 105 and stats["checked"] == 1
        assert stats["duplicates"] == (99 if changed else 0)
        assert stats["updated"] == int(changed)
        assert call(t, "news", q="首批已有更正")["total"] == int(changed)
        assert call(t, "news")["total"] == 205
        assert call(t, "news", q="虚构证据编号205")["total"] == 1
        assert snapshot(t, src)[source_key] == conversations.signature(path)[0]
        assert not daily_progress.pending(snapshot(t, src), daily.day(t.now))
        assert sync(t, src)["checked"] == 0
