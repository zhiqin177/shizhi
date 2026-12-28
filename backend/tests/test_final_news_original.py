"""Desktop daily-source reading. Fictional materials, local SQLite and in-process HTTP only."""

import pytest
from library_support import call, upload
from sqlalchemy import delete, event, select, update
from test_news_changes import make, post, story, submit
from test_organizer import seed
from test_reading_feed import dates, detail, page
from test_topic_frontier import METHOD, NOTICE, NOW, TEST
from test_topic_frontier import seed as deliver

from app.core.config import OWNER
from app.models.insights import Article
from app.models.library import Entry, Origin, Source, now_ms
from app.repositories.owned import writing
from app.services import library, reading_feed
from app.services.daily_evidence import legacy_key
from app.services.phones import snapshot
from app.services.research import digest, normalized
from app.tools import daily

NUMBERED = """# 今日 AI 资讯简报

1. **云舟 2.4 开放离线转写**
   - 在虚构的十五分钟课堂录音中，设备断网后仍能生成带时间轴的字幕。
   - **范围**：仅限受邀体验者，尚未验证多人讨论。
   - 来源：https://news.example/cloud

2. **星槐 3.1 语音测试**
   - 仅在固定网络进行，切换网络时结果未知。
   - 来源：https://news.example/star

延伸阅读 https://news.example/more"""


def receive(user, body, *, legacy=False, replace=False, ref="first", owner=OWNER):
    at = now_ms() - (500 if replace else 2000)
    with writing(user.state.db) as db:
        source = db.scalar(select(Source).where(Source.owner_id == owner, Source.kind == "grok_daily"))
        if not source:
            source = Source(
                owner_id=owner, kind="grok_daily", label="虚构资讯", identity=digest("test", owner)
            )
            db.add(source)
            db.flush()
        report = daily.Report(ref, "虚构资讯简报", body, at)
        outcome = library.put_daily(db, owner, source, report, at)
        assert outcome == ("updated" if replace else "added")
        entry = db.scalars(select(Entry).where(Entry.owner_id == owner, Entry.body == body)).one()
        if legacy:
            # The 0006 report key folded the content; its story key did not
            # have the s2 prefix and had no separate publication minute.
            entry.digest = digest("report", normalized(entry.body))
            db.execute(update(Origin).where(Origin.entry_id == entry.id).values(digest=entry.digest))
            for item in daily.parts(body, at, at):
                article = db.scalars(select(Article).where(Article.title == item.title)).one()
                original = item.prior_time or item
                article.fingerprint = legacy_key(original)
                article.excerpt = original.excerpt
                article.published_at = original.published_at
                article.stated_date = original.stated_date
                article.stated_time = False
        return entry.id, entry.version


@pytest.mark.parametrize("legacy", [False, True])
def test_numbered_with_children_is_two_complete_units_and_no_writes(user, legacy):
    eid, version = receive(user, NUMBERED, legacy=legacy)
    writes = []
    engine = user.state.db.kw["bind"]

    def watch(conn, cursor, sql, *args):
        if sql.lstrip().lower().startswith(("insert ", "update ", "delete ")):
            writes.append(sql.split()[0])

    event.listen(engine, "before_cursor_execute", watch)
    try:
        feed = page(user, daily_only=True)
        rows = sorted(feed["items"], key=lambda r: r["daily_original"]["report"]["position"])
        assert [row["title"] for row in rows] == ["云舟 2.4 开放离线转写", "星槐 3.1 语音测试"]
        for idx, row in enumerate(rows, 1):
            original = row["daily_original"]
            assert original["state"] == "available"
            assert original["report"] == dict(
                id=eid, version=version, title="虚构资讯简报", position=idx
            )
            info = detail(user, row["key"], daily_only=True, snapshot=feed["snapshot"])
            assert info["item"] == row and info["article_evidence"]["origin_ids"] == [eid]
            assert info["body_kind"] == "excerpt"
            assert "延伸阅读" not in str(row) and "/more" not in str(row)
        assert rows[0]["daily_original"]["text"] == (
            "在虚构的十五分钟课堂录音中，设备断网后仍能生成带时间轴的字幕。\n"
            "范围：仅限受邀体验者，尚未验证多人讨论。"
        )
        assert rows[0]["daily_original"]["url"] == "https://news.example/cloud"
        assert rows[1]["daily_original"]["text"] == "仅在固定网络进行，切换网络时结果未知。"
        assert rows[1]["daily_original"]["url"] == "https://news.example/star"
        with snapshot(user.state.db) as db:
            assert reading_feed.current(db, OWNER, rows[0]["key"], now_ms()).daily_original is None
    finally:
        event.remove(engine, "before_cursor_execute", watch)
    assert not writes and not user.accounts.calls and not user.calls
    assert call(user, "library/" + eid)["body"] == NUMBERED


def test_daily_scope_includes_specialist_news_not_reports_or_questions(user):
    deliver(user.state.db, [NOTICE, METHOD, TEST], OWNER, now_ms() - 500)
    question = seed(user, question=True, text="")
    upload(user, "虚构研究.md", "# 转写实验\n虚构的日常研究文稿。")
    scope = {"daily_only": True}
    rows = page(user, **scope)["items"]
    assert {r["section"] for r in rows} == {"news", "product", "tech"}
    assert {r["key"].split(":")[0] for r in rows} == {"article"}
    assert all(r["daily_original"]["state"] == "available" for r in rows)
    assert len(page(user, **scope, section="tech")["items"]) == 1
    assert not page(user, **scope, section="research")["items"]
    assert sum(d["count"] for d in dates(user, **scope)["days"]) == 3
    query = page(user, **scope, limit=1)
    page(user, 422, cursor=query["next_cursor"])
    page(user, 422, daily_only="true")
    detail(user, "entry:" + question["id"], 404, **scope)
    snap = query["snapshot"]
    page(user, 422, snapshot=snap)
    for index, row in enumerate(rows):
        assert query["items"] == [row]
        info = detail(user, row["key"], daily_only=True, snapshot=snap, anchor=rows[0]["key"])
        assert info["item"] == row
        assert info["return_key"] == rows[0]["key"]
        assert (info["previous"] or {}).get("key") == (rows[index - 1]["key"] if index else None)
        assert (info["next"] or {}).get("key") == (rows[index + 1]["key"] if index < 2 else None)
        if query["next_cursor"]:
            query = page(user, **scope, cursor=query["next_cursor"], limit=1)
    assert page(user, **scope, anchor=rows[1]["key"], snapshot=snap)["items"] == rows[1:]
    (other,) = page(user, section="research")["items"]
    assert other["daily_original"] is None and other["missing"] == "no_answer"


def test_same_headlines_distinct_originals_unabridged_no_duplicates(user):
    long = "在相同网络环境复现了虚构现象。" * 60 + "尾部仍有不确定性。"
    head = "【官方发布】云舟试用变更"
    one = f"{head}｜{long}｜[来源](https://news.example/a)"
    two = f"{head}|此次仅对移动端生效。|https://news.example/b"
    deliver(user.state.db, [one, one, two], OWNER, now_ms() - 400)
    rows = page(user, daily_only=True)["items"]
    assert len(rows) == 2
    assert {r["title"] for r in rows} == {"云舟试用变更"}
    sources = {r["daily_original"]["url"]: r for r in rows}
    first = sources["https://news.example/a"]
    assert first["daily_original"]["text"] == long
    assert "尾部" not in first["summary"] and "尾部" not in detail(user, first["key"])["body"]
    assert sources["https://news.example/b"]["daily_original"]["text"] == "此次仅对移动端生效。"


@pytest.mark.parametrize("separate", [False, True])
def test_two_possible_long_tails_never_choose_one(user, separate):
    base = "- 【官方发布】云舟试用变更｜" + "很长的正文。" * 100
    first, second = base + "通过。", base + "取消。"
    receive(user, "# 今日 AI 日报\n" + (first if separate else first + "\n" + second))
    if separate:
        receive(user, "# 另一份 AI 日报\n" + second, ref="other")
    (row,) = page(user, daily_only=True)["items"]
    assert row["daily_original"] == dict(state="ambiguous", text="", url="", report=None)
    assert detail(user, row["key"])["item"] == row


def test_title_link_summary_or_opaque_legacy_column_cannot_become_an_original(user):
    body = daily.structured(
        {"items": [{"title": "虚构试用体验", "summary": "仅记录了当日摘要。"}]}, now_ms(), "x"
    ).text
    body += (
        "\n- 【产品方法】潮汐新增录音定位｜摘要：可按句返回录音。｜https://news.example/tide"
        "\n- 【官方发布】飞羽试用延期｜https://news.example/feather"
        "\n- 【资讯】浮岛确认下一场报告"
        "\n- 【资讯】岩岛体验反馈｜原文：未提供"
        "\n- 【资讯】云舟测试待核实｜来源：https://a.example/one 以及 https://b.example/two"
    )
    receive(user, body)
    rows = page(user, daily_only=True)["items"]
    assert len(rows) == 6
    for row in rows:
        original = row["daily_original"]
        assert original["state"] == "missing" and original["text"] == ""
        assert original["report"]["position"] in range(1, 7)
    urls = {row["daily_original"]["url"] for row in rows}
    assert urls == {"", "https://news.example/tide", "https://news.example/feather"}


def test_legacy_minute_and_anchor_visible_words_stay_in_their_own_fields(user):
    stamp = "2020-12-31 23:30"
    body = (
        f"# 今日 AI 日报\n- 【官方发布】虚构试用延期｜仍限老用户。｜{stamp}｜https://news.example/end"
    )
    receive(user, body, legacy=True)
    (row,) = page(user, daily_only=True)["items"]
    assert row["daily_original"]["text"] == "仍限老用户。"
    assert not row["stated_time"] and stamp in detail(user, row["key"])["body"]
    receive(
        user, "# 今日 AI 日报\n- 【资讯】虚构测试｜[尚未](https://news.example/n)完成。", ref="link"
    )
    (link,) = page(user, q="尚未")["items"]
    assert link["daily_original"]["text"] == "尚未完成。"


def test_revised_receipt_does_not_reuse_cached_text_or_private_override(user):
    base = "# 今日 AI 日报\n- 【官方发布】云舟试用变更｜" + "很长的正文。" * 100
    eid, version = receive(user, base + "原计划周日。")
    (old,) = page(user)["items"]
    assert old["daily_original"]["text"].endswith("原计划周日。")
    same, updated = receive(user, base + "已改周五。", replace=True)
    assert same == eid and updated > version
    current = detail(user, old["key"])["item"]["daily_original"]
    assert current["report"]["version"] == updated
    assert current["text"].endswith("已改周五。") and "原计划周日" not in current["text"]
    with writing(user.state.db) as db:
        db.get(Entry, eid).edits = {"body": base + "私人补充。"}
    assert not page(user, daily_only=True)["items"]
    detail(user, old["key"], 404)


def test_withdrawals_and_local_corrections_cannot_supply_original(user, monkeypatch):
    monkeypatch.setattr(user.state.scheduler, "clock", lambda: max(NOW, now_ms()))
    first, second = submit(user, [story(201), story(240)])
    post(user, make(first))
    post(user, make(second, 2, "correct", stance="refute"))
    (row,) = page(user, daily_only=True)["items"]
    assert row["corrected"] and row["id"] == second["id"]
    assert "240毫秒" in row["daily_original"]["text"] and "201毫秒" not in str(row)
    detail(user, "article:" + first["id"], 404, daily_only=True)
    post(user, make(None, 3, "withdraw"))
    assert not page(user, daily_only=True)["items"]
    detail(user, row["key"], 404, daily_only=True)


@pytest.mark.parametrize("fault", ["changed_tail", "no_receipt", "other_owner", "wrong_source_owner"])
def test_an_unproved_delivery_never_expands_an_existing_excerpt(user, fault):
    base = "# 今日 AI 日报\n- 【资讯】云舟体验｜" + "长内容。" * 100
    eid, _ = receive(user, base + "正常尾段。")
    with writing(user.state.db) as db:
        if fault == "changed_tail":
            db.get(Entry, eid).body = base + "未核实的尾部。"
        elif fault == "no_receipt":
            db.execute(delete(Origin))
        elif fault == "other_owner":
            db.execute(update(Origin).values(owner_id="someone-else"))
        else:
            db.execute(update(Source).values(owner_id="someone-else"))
    (row,) = page(user, daily_only=True)["items"]
    assert row["daily_original"] == dict(state="missing", text="", url="", report=None)
    assert detail(user, row["key"])["item"] == row


def test_mark_unclear_boundaries_and_never_expose_nested_work_steps(user):
    mixed = NUMBERED + "\n- 【产品方法】其他标题｜内容尚未核实。"
    receive(user, mixed)
    rows = page(user, daily_only=True)["items"]
    assert rows and all(r["daily_original"]["state"] == "ambiguous" for r in rows)
    text = "# 今日 AI 日报\n- 【资讯】云舟体验｜" + "长内容。" * 100 + "｜测试命令：仅供内部。"
    receive(user, text, ref="work")
    (work,) = page(user, q="云舟体验")["items"]
    assert work["daily_original"]["state"] == "ambiguous" and "仅供内部" not in str(work)


def test_single_article_uses_receipt_edition_for_pin_and_verified_return(user):
    eid, version = receive(user, NUMBERED)
    row = next(r for r in page(user, daily_only=True)["items"] if "云舟" in r["title"])
    info = detail(user, row["key"], daily_only=True)
    assert info["daily_edition_id"] and "daily_edition_id" not in row
    phrase = row["daily_original"]["text"].splitlines()[0]
    offset = NUMBERED.index(phrase)
    ref = dict(
        id=eid,
        version=version,
        edition_id=info["daily_edition_id"],
        start=offset,
        end=offset + len(phrase),
    )
    saved = call(user, "reading/pins", "POST", 201, reference=ref, expected_quote=phrase, confirm=True)
    pin = call(user, "reading/pins/" + saved["id"], version=saved["version"])
    assert pin["reference"] == ref and pin["span"]["quote"] == phrase
    cite = dict(**ref, quote=phrase, title="虚构资讯简报", project_id=None)
    current = call(user, "library/ask/reference", "POST", **cite)
    assert current == dict(**cite, body=NUMBERED)
    receive(user, NUMBERED.replace("设备断网后", "课堂结束后"), replace=True)
    response = user.client.post("/api/v1/library/ask/reference", json=cite)
    assert response.status_code == 409


def test_digest_and_missing_daily_text_do_not_offer_pins(user):
    receive(
        user,
        "# 虚构周刊\n\n1. **合并说明**\n   - 摘要：属于这期的摘要。\n\n2. **第二个专题**\n   - 摘要：第二个摘要。",
    )
    rows = page(user, daily_only=True)["items"]
    assert len(rows) == 2
    for item in rows:
        assert detail(user, item["key"])["daily_edition_id"] is None
