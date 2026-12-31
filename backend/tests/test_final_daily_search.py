"""Synthetic daily deliveries and private lookalikes in an isolated SQLite instance."""

import base64
import json
import sqlite3
from contextlib import closing

import pytest
from library_support import call, grant, project, sync
from sqlalchemy import delete, event, select
from test_app_profiles import add, update
from test_final_news_original import receive
from test_grok_daily import MINUTE, MORNING, NINE, A, B, C, F, deliver
from test_news_changes import make, post, story, submit
from test_reading_feed import dates, detail, page
from test_topic_frontier import NOW, seed

from app.core.config import OWNER
from app.models.insights import Article, Bookmark
from app.models.library import Entry, Origin, Source, now_ms
from app.repositories import database as store
from app.repositories.owned import writing
from app.schemas.reading_feed import Days, Listing
from app.services import daily_original, reading_feed
from app.services.phones import snapshot
from app.tools import conversations, daily

LONG = "只覆盖安静环境的虚构记录。" * 60
TAIL = "蓝槐限定结论"
STORY = f"- 【资讯】虚构长文｜{LONG}{TAIL}。"
EMPTY = "- 【资讯】仅有标题的虚构报道｜https://news.example/empty"


def collect(t, kind, monkeypatch, *lines):
    if kind == "grok_daily":
        filename = (
            base64.b32encode(b"sand.client.abc.grok.transcript.demo").decode().lower().rstrip("=")
        )
        message = {
            "timestampMs": NINE - MINUTE,
            "role": "assistant",
            "message": {"content": MORNING + "\n".join(lines)},
        }
        (t.folder / (filename + ".blob")).write_text(json.dumps({"value": {"entries": [message]}}))
        monkeypatch.setattr(
            conversations,
            "local_location",
            lambda key: t.folder if key == "grok" else pytest.fail("unexpected cache access"),
        )
        source = grant(t, kind)
    else:
        path = deliver(t.folder / "日报.md", *lines)
        source = grant(t, kind, path if kind == "grok_file" else t.folder)
    t.now = NINE
    assert sync(t, source)["added"] == 1
    return source


@pytest.mark.parametrize("kind", daily.KINDS)
def test_additional_text_only_from_typed_deliveries(t, kind, tmp_path, monkeypatch):
    collect(t, kind, monkeypatch, A, B, C, F, STORY, EMPTY)
    # The profile purpose 'reports' authorizes reading a folder of ordinary
    # documents. Even a matching label, heading and layout do not certify news.
    private = tmp_path / "private"
    private.mkdir()
    deliver(private / "日报.md", STORY.replace(TAIL, "私人对照记录"))
    profile = add(t, purpose="reports", name="每日新闻")
    profile = update(t, profile, "permission", enabled=True, location=str(private))
    profile = update(t, profile, "collection", enabled=True)
    profile_source = next(s for s in call(t, "sources") if s["id"] == profile["source_id"])
    assert sync(t, profile_source)["added"] == 1
    # The scheduler is fixed at 09:00, but regular reports use the real
    # insertion clock. Do not ask a snapshot to see a future private entry.
    with t.state.db() as db:
        created = db.scalars(
            select(Entry.created_at).where(Entry.owner_id == OWNER, Entry.body.contains("私人对照记录"))
        ).one()
    if created > t.now:
        assert not page(t, q="私人对照记录")["items"]
        t.now = created

    scope = dict(daily_only=True)
    result = page(t, **scope)
    cards = result["items"]
    assert len(cards) == 6 and all(c["key"].startswith("article:") for c in cards)
    assert {c["section"] for c in cards} == {"product", "tech", "news"}
    assert {detail(t, c["key"], **scope)["article_evidence"]["channel"] for c in cards} == {
        "official",
        "independent",
        "community",
        "practice",
        "unknown",
    }
    assert sum(c["daily_original"]["state"] == "missing" for c in cards) == 1
    assert any(c["daily_original"]["text"].endswith(TAIL + "。") for c in cards)
    assert not page(t, q="私人对照记录", **scope)["items"]
    for term, section in (("同一手机", "tech"), ("220 毫秒", "tech"), ("评估 AI 功能", "product")):
        (found,) = page(t, q=term, **scope)["items"]
        assert found["section"] == section
    (local,) = page(t, q="私人对照记录")["items"]
    assert local["key"].startswith("entry:") and local["daily_original"] is None
    assert sum(d["count"] for d in dates(t, **scope)["days"]) == 6
    assert not t.state.accounts.calls


@pytest.mark.parametrize("kind", daily.KINDS)
def test_tail_identifies_only_its_own_story_in_each_source(t, kind, monkeypatch):
    other = STORY.replace("虚构长文", "相邻专题").replace(TAIL, "完全分离的结论")
    collect(t, kind, monkeypatch, STORY, other, A, EMPTY)
    for scope in ({}, {"daily_only": True}):
        result = page(t, **scope, q=TAIL)
        (card,) = result["items"]
        assert card["title"] == "虚构长文" and TAIL not in card["summary"]
        assert card["daily_original"]["text"] == LONG + TAIL + "。"
        selected = dict(**scope, q=TAIL, snapshot=result["snapshot"])
        opened = detail(t, card["key"], **selected)
        assert opened["item"] == card and not opened["previous"] and not opened["next"]
        assert TAIL not in opened["body"] and "完全分离" not in str(opened)
        assert sum(d["count"] for d in dates(t, **selected)["days"]) == 1
        (other_card,) = page(t, q="完全分离", **scope)["items"]
        assert other_card["title"] == "相邻专题"
        detail(t, other_card["key"], 404, **selected)
        page(t, 404, anchor=other_card["key"], **selected)
    assert not page(t, daily_only=True, q="news.example")["items"]


def test_very_long_original_literal_search_spans_visible_markup(t, monkeypatch):
    text = "虚构长篇。" * 23000
    keyword = "ECHO%_045"
    story = f"- 【资讯】季度观察｜{text}[EC](https://one.example/mock)HO%_045。"
    collect(t, "grok_file", monkeypatch, story)
    (row,) = page(t, q=keyword.lower(), daily_only=True)["items"]
    assert row["daily_original"]["text"] == text + keyword + "。"
    assert not page(t, q="EC_O%_045", daily_only=True)["items"]
    assert not page(t, q="one.example", daily_only=True)["items"]


def test_empty_link_markup_preserves_the_visible_text_as_a_literal(user):
    receive(user, "# 今日 AI 日报\n- 【资讯】虚构报道｜" + LONG + "[图示]()终止。")
    (row,) = page(user, daily_only=True, q="图示终止")["items"]
    assert row["daily_original"]["text"].endswith("图示终止。")


def test_ambiguous_repeated_long_tails_do_not_make_either_version_searchable(t, monkeypatch):
    collect(t, "grok_file", monkeypatch, STORY, STORY + "不同的尾段。")
    (row,) = page(t, daily_only=True)["items"]
    assert row["daily_original"]["state"] == "ambiguous"
    for word in (TAIL, "不同的尾段"):
        assert not page(t, daily_only=True, q=word)["items"]
        assert not dates(t, daily_only=True, q=word)["days"]


def test_scoped_long_matches_before_paging_dates_and_both_neighbors(t, monkeypatch):
    lines = [
        STORY,
        STORY.replace("虚构长文", "云舟静室"),
        STORY.replace("资讯", "产品方法").replace("虚构长文", "云舟手册"),
        STORY.replace("虚构长文", "前日报道") + "｜2026-12-30",
        B.replace("12 段录音", LONG + TAIL + "12 段录音"),
        A,
    ]
    source = collect(t, "grok_folder", monkeypatch, *lines)
    scope = dict(daily_only=True, q=TAIL)
    first = page(t, **scope, limit=2)
    expected = [c for c in page(t, daily_only=True)["items"] if TAIL in c["daily_original"]["text"]]
    assert len(expected) == 5
    assert first["next_cursor"]
    # A late arrival would sort before the existing results on a fresh read.
    t.now += MINUTE
    deliver(t.folder / "补录.md", STORY.replace("虚构长文", "后来才收到"), at=t.now)
    assert sync(t, source)["added"] == 1
    assert len(page(t, **scope)["items"]) == 6
    second = page(t, **scope, limit=2, cursor=first["next_cursor"])
    last = page(t, **scope, limit=2, cursor=second["next_cursor"])
    rows = first["items"] + second["items"] + last["items"]
    assert not last["next_cursor"] and [c["key"] for c in rows] == [c["key"] for c in expected]
    assert [(c["day"], c["day_end"]) for c in rows] == [
        ("2026-12-31", False),
        ("2026-12-31", False),
        ("2026-12-31", False),
        ("2026-12-31", True),
        ("2026-12-30", True),
    ]
    snap = dict(**scope, snapshot=first["snapshot"])
    for i, card in enumerate(rows):
        opened = detail(t, card["key"], anchor=rows[1]["key"], **snap)
        assert opened["return_key"] == rows[1]["key"] and opened["item"] == card
        assert (opened["previous"] or {}).get("key") == (rows[i - 1]["key"] if i else None)
        assert (opened["next"] or {}).get("key") == (rows[i + 1]["key"] if i < 4 else None)
    assert page(t, anchor=rows[1]["key"], **snap)["items"] == rows[1:]
    assert [d["count"] for d in dates(t, **snap)["days"]] == [4, 1]
    assert len(page(t, day="2026-12-30", **scope)["items"]) == 1
    for section, count in (("news", 4), ("product", 1), ("tech", 1), ("research", 0)):
        assert len(page(t, section=section, **scope)["items"]) == count
    project_id = project(t)["id"]
    with writing(t.state.db) as db:
        db.add(
            Bookmark(
                owner_id=OWNER, article_id=rows[1]["id"], target=rows[1]["key"], project_id=project_id
            )
        )
    for extra in (dict(favorites_only=True), dict(project_id=project_id)):
        (marked,) = page(t, **scope, **extra)["items"]
        assert marked["key"] == rows[1]["key"]
        detail(t, rows[0]["key"], 404, **scope, **extra)
    page(t, 422, q="另一种搜索", daily_only=True, cursor=first["next_cursor"])
    page(t, 422, q=TAIL, snapshot=first["snapshot"])


def test_review_values_are_not_searchable_as_public_news(t, monkeypatch):
    collect(t, "grok_file", monkeypatch, B.replace("12 段录音", LONG + TAIL + "12 段录音"))
    (card,) = page(t, daily_only=True)["items"]
    article = detail(t, card["key"])["article_evidence"]
    private = "个人复盘备忘"
    result = call(
        t,
        "news/" + article["id"] + "/evidence",
        "PUT",
        version=article["version"],
        kind=article["kind"],
        topic=article["topic"],
        facts={**article["facts"], "result": private, "conditions": "个人条件核验"},
        confirm=True,
    )
    assert result["reviewed"]
    for phrase in (private, "个人条件核验"):
        assert not page(t, q=phrase, daily_only=True)["items"]
        assert not dates(t, q=phrase, daily_only=True)["days"]
    for term in [TAIL, "同一手机", "220 毫秒"]:
        (visible,) = page(t, q=term, daily_only=True)["items"]
        assert visible["id"] == article["id"]
        assert private not in str(visible["daily_original"])


@pytest.mark.parametrize("legacy", [False, True])
def test_full_text_follows_same_receipt_replacement_and_legacy_clock(user, legacy):
    line = STORY + "｜2020-12-31 23:30"
    body = "# 今日 AI 日报\n" + line
    eid, version = receive(user, body, legacy=legacy)
    (first,) = page(user, q=TAIL, daily_only=True)["items"]
    assert first["daily_original"]["report"]["id"] == eid
    if not legacy:
        replacement = "另一次发布"
        same, newer = receive(user, body.replace(TAIL, replacement), replace=True)
        assert same == eid and newer > version
        assert not page(user, q=TAIL, daily_only=True)["items"]
        (changed,) = page(user, q=replacement, daily_only=True)["items"]
        assert changed["id"] == first["id"] and changed["daily_original"]["report"]["version"] == newer


@pytest.mark.parametrize(
    "fault", ["another_owner", "missing_receipt", "source_kind", "changed_tail", "personal_edit"]
)
def test_unproved_tail_cannot_match(user, fault):
    body = "# 今日 AI 日报\n" + STORY
    eid, _ = receive(user, body)
    assert len(page(user, q=TAIL, daily_only=True)["items"]) == 1
    with writing(user.state.db) as db:
        if fault == "another_owner":
            db.scalar(select(Source)).owner_id = "another-owner"
        elif fault == "missing_receipt":
            db.execute(delete(Origin))
        elif fault == "source_kind":
            db.scalar(select(Source)).kind = "reports"
        elif fault == "changed_tail":
            db.get(Entry, eid).body = body + "不确定文字"
        else:
            db.get(Entry, eid).edits = {"body": body + "不确定文字"}
    for term in (TAIL, "不确定文字"):
        assert not page(user, q=term, daily_only=True)["items"]


def test_distinct_reports_conflicting_tails_and_proof_cap(user):
    for i in range(11):
        receive(user, f"# 今日 AI 日报 {i}\n" + STORY, ref=str(i))
        if i in (0, 9):
            assert len(page(user, q=TAIL, daily_only=True)["items"]) == 1
    (card,) = page(user, daily_only=True)["items"]
    assert card["daily_original"]["state"] == "ambiguous"
    assert not page(user, daily_only=True, q=TAIL)["items"]


def test_core_word_common_to_two_different_long_tails_does_not_match(user):
    for i in (1, 2):
        receive(user, "# 今日 AI 日报\n" + STORY + f"口径{i}。", ref=str(i))
    assert not page(user, daily_only=True, q=TAIL)["items"]
    (card,) = page(user, daily_only=True)["items"]
    assert card["daily_original"]["state"] == "ambiguous"


def test_retracted_article_cannot_match_an_existing_snapshot(user, monkeypatch):
    monkeypatch.setattr(user.state.scheduler, "clock", lambda: max(now_ms(), NOW))
    (card,) = submit(user, [story(201).replace("独立记录首字延迟。", LONG + TAIL)])
    post(user, make(card))
    scope = dict(daily_only=True, q=TAIL)
    first = page(user, **scope)
    (row,) = first["items"]
    post(user, make(None, 2, "withdraw"))
    scope["snapshot"] = first["snapshot"]
    assert not page(user, **scope)["items"] and not dates(user, **scope)["days"]
    detail(user, row["key"], 404, **scope)


def test_long_summary_and_display_only_url_never_become_searchable_originals(user):
    body = daily.structured(
        {"items": [{"title": "虚构实验", "summary": LONG + TAIL}]}, now_ms(), "one"
    ).text
    receive(user, body)
    (row,) = page(user, daily_only=True)["items"]
    assert row["daily_original"]["state"] == "missing"
    assert not page(user, daily_only=True, q=TAIL)["items"]


@pytest.mark.parametrize("encoding", ["UTF-8", "UTF-16le", "UTF-16be"])
def test_reexecuting_a_compiled_statement_rechecks_each_owners_delivery(tmp_path, encoding):
    with closing(sqlite3.connect(tmp_path / "shizhi.sqlite3")) as conn:
        conn.execute("PRAGMA encoding='" + encoding + "'")
        conn.execute("CREATE TABLE example(value TEXT)")
    with store.database(tmp_path) as factory:
        seed(factory, [STORY[2:]], at=NOW - 100)
        seed(factory, [STORY[2:].replace(TAIL, "另一位读者")], owner="b", at=NOW - 100)
        search = select(Article.id).where(daily_original.matches("a", TAIL, NOW))
        with writing(factory) as db:
            entry = db.scalar(select(Entry).where(Entry.owner_id == "a"))
            original = entry.body
            found = db.scalars(search).all()
            assert len(found) == 1 and db.scalars(search).all() == found
            assert not db.scalar(
                select(Article.id).where(daily_original.matches("a", "另一位读者", NOW))
            )
            # A mismatched body can have the same first 360 characters and version.
            entry.body = original + "。"
            assert not db.scalars(search).all()
            entry.body = original
            assert db.scalars(search).all() == found
        with snapshot(factory) as db:
            assert not reading_feed.page(db, "b", Listing(daily_only=True, q=TAIL), NOW).items


def test_two_thousand_cards_check_one_receipt_with_no_entry_loads_or_writes(tmp_path, monkeypatch):
    payloads, checks, loaded, writes = [], [], [], []
    reader = store.search_reader
    visibility = store.daily_reader

    def count_checks(*args):
        read = visibility(*args)

        def observe(*values):
            if len(values) == 11:
                checks.append(len(values[-1]))
            return read(*values)

        return observe

    def count(*args):
        check = reader(*args)

        def observe(*values):
            if len(values) == 14:
                payloads.append(len(values[11]))
            return check(*values)

        return observe

    def record(row, context):
        loaded.append(row.id)

    def watch(conn, cursor, sql, *args):
        if sql.lstrip().lower().startswith(("insert ", "update ", "delete ")):
            writes.append(sql.split()[0])

    monkeypatch.setattr(store, "search_reader", count)
    monkeypatch.setattr(store, "daily_reader", count_checks)
    with store.database(tmp_path) as factory:
        lines = [STORY[2:], *(f"【资讯】相邻条目{i}｜这份虚构记录尚待核实。" for i in range(1999))]
        seed(factory, lines, at=NOW - 1)
        event.listen(Entry, "load", record)
        engine = factory.kw["bind"]
        event.listen(engine, "before_cursor_execute", watch)
        try:
            with snapshot(factory) as db:
                result = reading_feed.days(db, "a", Days(q=TAIL, daily_only=True), NOW)
                assert sum(item.count for item in result.days) == 1
                assert len(payloads) == len(checks) == 1 and payloads[0] > 40000
                payloads.clear()
                checks.clear()
                assert not reading_feed.days(db, "a", Days(q="无关内容", daily_only=True), NOW).days
                assert len(payloads) == len(checks) == 1
        finally:
            event.remove(Entry, "load", record)
            event.remove(engine, "before_cursor_execute", watch)
    assert not loaded and not writes
