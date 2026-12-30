"""Owner-scoped continuous reading and return positions. Only isolated test DBs."""

import pytest
from library_support import call, consent, project, upload
from sqlalchemy import delete, event, insert, update
from test_news_changes import make, post, story, submit
from test_organizer import A, Q, before, response, result, seed, send
from test_project_topics import link
from test_research_replay import offline
from test_topic_frontier import METHOD, NOTICE, NOW, TEST
from test_topic_frontier import seed as deliver

from app.core.config import OWNER
from app.models.insights import ArticleOrigin, Bookmark
from app.models.library import Entry, now_ms
from app.models.tables import BrowserSession
from app.repositories.owned import writing
from app.services import reading_feed
from app.services.phones import snapshot
from app.tools import providers

ROUTE = "reading/feed"


def page(t, status=200, **kw):
    return call(t, ROUTE, "POST", status, **kw)


def detail(t, key, status=200, **kw):
    return call(t, ROUTE + "/detail", "POST", status, key=key, **kw)


def dates(t, **kw):
    return call(t, ROUTE + "/days", "POST", **kw)


def test_all_sections_and_current_source_not_enclosing_digest(user):
    deliver(
        user.state.db,
        [NOTICE, METHOD, "【社区反馈】银湖 3.0 的用户体验｜有人表示加载界面偏慢。"],
        OWNER,
        now_ms(),
    )
    seed(user, question=True, text=A)
    upload(user, "实验.md", "# 飞鸟\n在冷启动时重复测试。")
    feed = page(user)
    assert {i["section"] for i in feed["items"]} == {"product", "tech", "news", "research"}
    assert not any(i["title"] == "AI 日报" for i in feed["items"])
    for item in feed["items"]:
        assert "body" not in item
        assert item["summary_kind"] == "excerpt"
        info = detail(user, item["key"])
        assert info["item"] == item
        if item["key"].startswith("article:"):
            assert info["body_kind"] == "excerpt"
            assert info["article_evidence"]["origin_ids"] and item["risk"]
            assert info["url"] == info["article_evidence"]["url"]
        else:
            assert info["body_kind"] == "original"
            assert info["entry_evidence"]["body"]["edition_id"]
        assert item["key"] in {x["key"] for x in page(user, section=item["section"])["items"]}
    assert not user.accounts.calls and not user.calls


def test_missing_answer_visible_without_opening(user):
    seed(user, question=True, text="")
    (row,) = page(user, section="research")["items"]
    assert row["title"] == Q and row["missing"] == "no_answer" and row["risk"]
    assert row["summary_kind"] == "missing" and not row["summary"]
    assert detail(user, row["key"])["body"] == ""


@pytest.mark.parametrize("answer", [A, ""])
def test_today_all_keeps_questions_in_their_own_section(user, answer):
    deliver(user.state.db, [NOTICE, TEST, METHOD], OWNER, now_ms())
    question = seed(user, question=True, text=answer)
    key = "entry:" + question["id"]
    daily = dict(section="all", daily_only=True)
    articles = page(user, **daily)["items"]
    keys = [item["key"] for item in articles]
    assert len(keys) == 3 and all(k.startswith("article:") for k in keys)
    assert {row["section"] for row in articles} == {"news", "tech", "product"}
    assert sum(d["count"] for d in dates(user, **daily)["days"]) == 3
    assert page(user, q=Q, **daily)["items"] == []
    assert dates(user, q=Q, **daily)["days"] == []
    detail(user, key, 404, **daily)
    page(user, 404, anchor=key, **daily)
    cursor = None
    for i, expected in enumerate(keys):
        part = page(user, **daily, limit=1, cursor=cursor)
        assert [item["key"] for item in part["items"]] == [expected]
        info = detail(user, expected, snapshot=part["snapshot"], **daily)
        assert (info["previous"] or {}).get("key") == (keys[i - 1] if i else None)
        assert (info["next"] or {}).get("key") == (keys[i + 1] if i + 1 < len(keys) else None)
        cursor = part["next_cursor"]
        assert bool(cursor) == (i + 1 < len(keys))

    research = dict(section="research", q=Q)
    (result,) = page(user, **research)["items"]
    assert result["key"] == key and result["missing"] == ("" if answer else "no_answer")
    assert detail(user, key, **research)["body"] == answer
    assert [item["key"] for item in page(user, q=Q)["items"]] == [key]
    assert not user.accounts.calls and not user.calls


def test_real_local_summary_contract_and_manual_version(user, monkeypatch):
    art = seed(user)
    entry = seed(user, question=True, text=A)
    monkeypatch.setattr(providers, "chatgpt", lambda req, cfg, usage, **kw: response(req, cfg, usage))
    batch = before(user, art, entry)
    send(user, batch)
    assert result(user, batch)["state"] == "done"
    feed = page(user)
    assert len(feed["items"]) == 2
    assert all(i["model"] and i["summary_kind"] == "ai" for i in feed["items"])
    assert {i["title"] for i in feed["items"]} == {Q, "弦音 2.0 测试"}
    k = "entry:" + entry["id"]
    call(user, "library/" + entry["id"], "PATCH", **consent(entry), body="修订后只讨论背景声。")
    detail(user, k, 409, version=entry["version"])
    page2 = detail(user, k)
    assert page2["body_kind"] == "manual"
    assert page2["item"]["summary_kind"] == "excerpt" and not page2["item"]["model"]


def test_date_cutoffs_and_keyset_anchor_across_restart(paths):
    with offline(paths) as t:
        now = now_ms()
        ids = [upload(t, f"文稿{j}.md", f"这份手记第{j}号。")["entry"]["id"] for j in range(6)]
        with writing(t.client.app.state.db) as db:
            for j, key in enumerate(ids):
                db.execute(
                    update(Entry).where(Entry.id == key).values(published_at=now - j // 3 * 86400000)
                )
        one = page(t, limit=2)
        assert not any(i["day_end"] or i["today_end"] for i in one["items"])
        late = upload(t, "补录.md", "中间补进来的文章。")["entry"]
        with writing(t.client.app.state.db) as db:
            db.execute(update(Entry).where(Entry.id == late["id"]).values(published_at=now - 600))
    with offline(paths) as t:
        two = page(t, cursor=one["next_cursor"], limit=2)
        three = page(t, cursor=two["next_cursor"], limit=2)
        assert not three["next_cursor"]
        rows = one["items"] + two["items"] + three["items"]
        assert [r["id"] for r in rows] == sorted(ids[:3], reverse=True) + sorted(ids[3:], reverse=True)
        assert [i for i, r in enumerate(rows) if r["today_end"]] == [2]
        assert [i for i, r in enumerate(rows) if r["day_end"]] == [2, 5]
        snap = two["snapshot"]
        assert one["snapshot"] == snap
        current = detail(t, rows[0]["key"], snapshot=snap)
        assert current["previous"] is None
        for i in range(1, 6):
            assert current["next"]["key"] == rows[i]["key"]
            current = detail(t, current["next"]["key"], snapshot=snap, anchor=rows[0]["key"])
            assert current["previous"]["key"] == rows[i - 1]["key"]
        assert current["next"] is None and current["return_key"] == rows[0]["key"]
        assert page(t, snapshot=snap, anchor=current["return_key"])["items"] == rows
        days = dates(t, limit=1, snapshot=snap)
        assert days["days"] == [dict(day=one["today"], count=3)]
        other = dates(t, snapshot=snap, before=days["next_before"])
        assert other["days"][0]["count"] == 3 and other["next_before"] is None
        assert len(page(t, day=rows[-1]["day"])["items"]) == 3
        assert len(page(t)["items"]) == 7


def test_scoped_search_tags_and_neighbor_boundaries(user):
    p = project(user)
    for n in range(3):
        link(user, p, f"观察滚动卡顿 {n}。", f"实测{n}.md")
    upload(user, "其他.md", "其他项目也有观察滚动卡顿。")
    scope = dict(project_id=p["id"], q="滚动卡顿")
    rows = page(user, **scope)["items"]
    assert len(rows) == 3 and all(i["project_ids"] == [p["id"]] for i in rows)
    assert detail(user, rows[0]["key"], **scope)["previous"] is None
    assert detail(user, rows[-1]["key"], **scope)["next"] is None
    detail(user, rows[0]["key"], 404, q="不能命中")
    cursor = page(user, limit=1, **scope)["next_cursor"]
    page(user, 422, cursor=cursor, q="不相同")
    row = rows[0]
    call(user, "library/" + row["id"], "PATCH", **consent(row), tags=["树影特辑"])
    (chosen,) = page(user, q="树影特辑")["items"]
    assert chosen["id"] == row["id"]


def test_owner_and_withdrawal_in_history_and_scope(user):
    art = seed(user)
    foreign = seed(user, owner="someone-else", question=True, text=A)
    key = "article:" + art["id"]
    other = "entry:" + foreign["id"]
    p = project(user)
    with writing(user.state.db) as db:
        db.add(Bookmark(owner_id=OWNER, article_id=art["id"], target=key, project_id=p["id"]))
    (saved,) = page(user, project_id=p["id"])["items"]
    assert saved["key"] == key and saved["favorite"]
    detail(user, other, 404)
    with snapshot(user.state.db) as db:
        assert set(reading_feed.current_many(db, OWNER, [other, key], now_ms())) == {key}
    with writing(user.state.db) as db:
        db.execute(delete(ArticleOrigin).where(ArticleOrigin.article_id == art["id"]))
    assert not page(user)["items"]
    detail(user, key, 404)
    with snapshot(user.state.db) as db:
        assert reading_feed.current(db, OWNER, key, now_ms()) is None


def test_withdrawn_and_superseded_are_not_readable(user, monkeypatch):
    # Public-news fixtures timestamp receipts at their own frozen delivery clock.
    monkeypatch.setattr(user.state.scheduler, "clock", lambda: max(NOW, now_ms()))
    a, b = submit(user, [story(201), story(240)])
    post(user, make(a))
    post(user, make(b, 2, "correct", stance="refute"))
    detail(user, "article:" + a["id"], 404)
    assert [i["id"] for i in page(user)["items"]] == [b["id"]]
    post(user, make(None, 3, "withdraw"))
    assert not page(user)["items"] and not dates(user)["days"]
    detail(user, "article:" + b["id"], 404)


def test_large_page_fetches_no_more_bodies_than_the_window(user):
    at = now_ms()
    with writing(user.state.db) as db:
        db.execute(
            insert(Entry),
            [
                dict(
                    owner_id=OWNER,
                    title=f"笔记 {n}",
                    body="正文" * 300,
                    category="report",
                    digest=f"{n:064x}",
                    published_at=at - n,
                )
                for n in range(2000)
            ],
        )
    loaded = []

    def observe(row, ctx):
        loaded.append(row.id)

    event.listen(Entry, "load", observe)
    try:
        one = page(user, limit=9)
        assert len(loaded) == len(one["items"]) == 9
        loaded.clear()
        assert sum(d["count"] for d in dates(user)["days"]) == 2000 and not loaded
        with snapshot(user.state.db) as db:
            batch = reading_feed.current_many(db, OWNER, [i["key"] for i in one["items"]], now_ms())
        assert len(batch) == len(loaded) == 9
    finally:
        event.remove(Entry, "load", observe)


def test_session_revoked_before_return(user):
    hit = []
    engine = user.state.db.kw["bind"]

    def logout(conn, cursor, sql, *args):
        if not hit and "FROM library_entries" in sql:
            hit.append(True)
            with writing(user.state.db) as db:
                db.execute(delete(BrowserSession))

    event.listen(engine, "before_cursor_execute", logout)
    try:
        page(user, 401)
        assert hit
    finally:
        event.remove(engine, "before_cursor_execute", logout)


@pytest.mark.parametrize(
    "data",
    [
        {"limit": 0},
        {"limit": 51},
        {"limit": True},
        {"cursor": "wrong"},
        {"q": "x" * 141},
        {"section": "other"},
        {"project_id": "x"},
        {"day": "9999-12-31"},
        {"owner_id": "other"},
        {"snapshot": "a"},
        {"send": True},
        {"anchor": "fake"},
    ],
)
def test_invalid_scopes(user, data):
    page(user, 422, **data)
