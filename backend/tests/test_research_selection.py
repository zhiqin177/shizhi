"""Local, invented turns. Exercise the importer and both reading surfaces."""

import pytest
from library_support import answer_message, call, grant, sync, user_message, write_export
from test_brief_issues import NOON, publish
from test_brief_issues import timeline as timeline
from test_organizer import before, seed
from test_reading_feed import dates, detail, page
from test_research_readability import ANSWER, QUESTION, add_stored
from test_research_replay import offline

from app.models.library import Source
from app.services import library, scheduler
from app.services.research import Message, digest, pair, question_only
from app.services.research_visibility import readable
from app.tools.documents import ReadIssue

ORDER = "那你把展馆的查询按钮接通，展览就用虚构场次。"
BOT = "Look around: find what is waiting on your own test queue."
LEAD = "只有在两次写入没有共用幂等键时，重试才可能产生重复消息。"
ORIGINAL = (
    "我会分三部分说明。\n" + "先列出实验条件。\n" * 36 + "**结论：**" + LEAD + "\n\n具体示例如下。"
)
MISSING = "部署以后为什么会出现 401？"


@pytest.mark.parametrize(
    "text",
    [
        ORDER,
        BOT,
        "麻烦把展馆的两处标识修正一下。",
        "那你继续处理一下。",
        "那你再检查一下可以吗？",
        "重新测试，可以吗？",
        "这个呢？",
        "你确认吗？",
        "为什么？",
        "再说详细一点呢？",
        "这个是什么？",
        "是这样吧？",
        "能不能再详细一点？",
        "Why?",
        "那现在呢？",
        "请确认当前的操作是否正确？",
        "你觉得呢？",
        "我想问一下，这个怎么样？",
        "为什么会这样呢？",
        "请按照演练表继续执行。",
        "请将展馆导览做出来，给我预览稿。",
        "备份样本后将校样更新到展台。",
        "有必要吗？",
        "你看到我说的了吗？",
        "研究一下这个",
        "有例子吗？",
        "Please check it again?",
        "这个会影响吗？",
        "是吗？",
        "还有什么问题吗？",
        "您想打开的是哪个应用？可以提供应用名或发截图。",
    ],
)
def test_noise_with_a_question_mark_or_a_previous_turn(text):
    assert not question_only(text, True)
    assert not readable(text, "") and not readable(text, ANSWER)
    rows, filtered, _ = pair(
        [Message("t", "m", "user", text, 1, 1)], "orca", state={"t": (True, False, {})}
    )
    assert not rows and filtered == 1


@pytest.mark.parametrize(
    "text",
    [
        "那多副本呢？",
        "那价格呢？",
        MISSING,
        "为什么语音输入需要单独授权？",
        "NO_REPLY 在机器人协议里是什么意思？",
        "What is a heartbeat?",
        "那把缓存改成多副本，成本会增加多少？",
        "你确认身份时为什么需要第二个因素？",
        "A、B 有什么区别？",
        "把数据保留两年是否合规？",
        "把镜头反过来能否成像？",
        "把面粉换成全麦粉会有什么影响？",
        "那换成单设备呢？",
        "研究一下这个版本为何更省电？",
        "备份核验后如何还原订单？",
        "那你把两种算法作比较时如何控制变量？",
    ],
)
def test_technical_questions_keep_their_subject_even_when_unanswered(text):
    assert question_only(text, True)
    assert readable(text, "") and readable(text, ANSWER)


@pytest.mark.parametrize("token", ["NO_REPLY", "HEARTBEAT_OK", "  no_reply\n", "[NO_REPLY]"])
def test_markers_are_not_answers_or_competing_alternatives(user, token):
    def check(*answers):
        return call(user, "home/check", "POST", question=QUESTION, answers=list(answers))

    assert check(token)["state"] == "searchable"
    assert check(token, ANSWER)["answer"] == ANSWER
    assert check(token, ANSWER, LEAD)["state"] == "searchable"
    text = "NO_REPLY 表示不向用户发送消息。"
    assert check(text)["answer"] == text
    assert call(user, "library")["total"] == 0
    # A control token imported by an earlier version cannot be reused as
    # evidence for an organizer task, even through the original raw entry.
    pick = seed(user, text=token, question=True)
    result = before(user, pick, status=422)
    assert result["error"]["code"] == "no_answer"
    assert not user.calls and not user.accounts.calls


@pytest.mark.parametrize("writer", [6, 7, 8, 9])
def test_import_selection_keeps_paging_and_exact_turns_on_restart(paths, tmp_path, monkeypatch, writer):
    rows = [
        user_message(QUESTION, "q"),
        answer_message(ORIGINAL, "q"),
        user_message(ORDER, "cmd"),
        answer_message("已执行。", "cmd"),
        user_message(BOT, "bot"),
        answer_message("NO_REPLY", "bot"),
        user_message(MISSING, "second"),
        answer_message("HEARTBEAT_OK", "second"),
    ]
    path = write_export(tmp_path / "selection.json", rows)
    key = digest("orca_export", path.name)
    put = library.put_research

    def fail_second(db, owner, source, turn, **kw):
        if turn.title == MISSING:
            raise ReadIssue("interrupted")
        return put(db, owner, source, turn, **kw)

    with offline(paths) as user:
        source = grant(user, "orca_export", path)
        with monkeypatch.context() as patch:
            # Create an actual v6 or current checkpoint. Resume below with the
            # unpatched scheduler, not the writer used for this first batch.
            if writer in (6, 7, 8):
                patch.setattr(scheduler, "RESEARCH_CURSOR_VERSION", writer)
            patch.setattr(scheduler, "RESEARCH_PAGE", 1)
            patch.setattr(library, "put_research", fail_second)
            stats = sync(user, source, "interrupted")
        with user.client.app.state.db() as db:
            mark = db.get(Source, source["id"]).checkpoint[key]
            assert (mark["qa"], mark["next"]) == (writer, 3)
        assert stats["filtered"] == 2 and call(user, "library")["total"] == 1
    with offline(paths) as user:
        done = sync(user, source)
        assert done["added"] == done["missing"] == 1 and not done["duplicates"]
        assert sync(user, source)["checked"] == 0
        assert call(user, "library")["total"] == 2
        by_title = {x["title"]: x for x in page(user, section="research")["items"]}
        assert set(by_title) == {QUESTION, MISSING}
        row = by_title[MISSING]
        assert row["missing"] == "incomplete" and row["summary_kind"] == "missing"
        opened = detail(user, row["key"])
        assert opened["body_kind"] == "missing" and not opened["body"]
        proof = opened["entry_evidence"]["sources"]
        assert proof and all(x["source"] == "orca" and x["relation"] != "supports" for x in proof)
        assert detail(user, by_title[QUESTION]["key"])["body"] == ORIGINAL


def test_historical_selection_applies_before_search_calendar_and_offsets(user):
    rows = [
        (ORDER, ANSWER),
        (QUESTION, ORIGINAL),
        (BOT, "NO_REPLY"),
        ("这个呢？", ""),
        (MISSING, "NO_REPLY"),
        ("如何避免重复消息？", ""),
    ]
    ids = add_stored(user, rows)
    raw = [call(user, "library/" + uid) for uid in ids]

    def selected(**params):
        return call(user, "library", readable_only=True, category="question", **params)

    assert selected()["total"] == 3
    assert selected(q="查询按钮接通")["total"] == 0
    assert call(user, "library", q="查询按钮接通")["total"] == 1
    assert selected(q="实验条件")["total"] == 1
    (hit,) = page(user, q="实验条件")["items"]
    assert "实验条件" in hit["summary"]
    assert detail(user, hit["key"], q="实验条件")["item"] == hit
    assert selected(missing=True)["total"] == 2
    cards = [selected(offset=i, limit=1)["items"][0] for i in range(3)]
    by_id = {c["id"]: c for c in cards}
    assert set(by_id) == {ids[1], ids[4], ids[5]}
    assert by_id[ids[1]]["excerpt"].startswith(LEAD)
    assert by_id[ids[4]]["missing"] and not by_id[ids[4]]["excerpt"]
    scope = dict(section="research")
    first = page(user, limit=1, **scope)
    second = page(user, limit=2, cursor=first["next_cursor"], **scope)
    assert not second["next_cursor"]
    answer, gap, pending = first["items"] + second["items"]
    assert [x["id"] for x in (answer, gap, pending)] == [ids[1], ids[4], ids[5]]
    assert sum(x["count"] for x in dates(user, **scope)["days"]) == 3
    assert answer["summary_kind"] == "excerpt" and answer["summary"].startswith(LEAD)
    assert detail(user, answer["key"], **scope)["body"] == ORIGINAL
    assert not gap["summary"] and gap["missing"] == "incomplete"
    d = detail(user, gap["key"], **scope)
    assert d["previous"]["key"] == answer["key"] and d["next"]["key"] == pending["key"]
    assert d["body"] == "" and d["body_kind"] == "missing"
    assert d["entry_evidence"]["sources"][0]["relation"] != "supports"
    assert call(user, "library")["total"] == len(rows)
    assert [call(user, "library/" + uid) for uid in ids] == raw
    assert not user.accounts.calls and not user.calls


def test_live_brief_preserves_source_without_publishing_an_empty_receipt(timeline):
    add_stored(
        timeline, [(ORDER, ANSWER), (BOT, "NO_REPLY"), (QUESTION, "NO_REPLY")], timeline.now - 1000
    )
    for options in ({}, {"cutoff": NOON}):
        if options:
            assert publish(timeline, NOON) == 1
        brief = call(timeline, "briefs", **options)
        (item,) = brief["items"]
        assert item["title"] == QUESTION and item["sources"] == ["orca"]
        assert item["missing"] and item["excerpt"] == ""


def test_verbatim_answer_leads_are_specific_and_conservative(user):
    values = [
        (
            "什么是重复请求？",
            "结论：重复请求会重放一次操作。\n仅在缺少校验时才有重复写入风险。",
            "重复请求会重放一次操作。 仅在缺少校验时才有重复写入风险。",
        ),
        ("重试的局限有哪些？", "有两种场景。\n结论：甲很快。\n结论：乙更稳定。", "有两种场景。"),
        (
            "如何复现日志中的消息？",
            "仅是错误日志示例。\n\x60\x60\x60\n结论：这是一段引用。\n\x60\x60\x60",
            "仅是错误日志示例。",
        ),
        ("如何检验重复投递？", "任务已完成。\n" + ANSWER, ANSWER),
    ]
    add_stored(user, [(title, body) for title, body, _ in values])
    items = {item["title"]: item for item in page(user, section="research")["items"]}
    for title, body, prefix in values:
        item = items[title]
        assert item["summary"].startswith(prefix)
        assert detail(user, item["key"])["body"] == body


def test_unkeyed_work_reply_does_not_slide_back_to_a_real_question():
    steps = [
        Message("t", "a", "user", QUESTION, 1, 1),
        Message("t", "b", "user", ORDER, 2, 2),
        Message("t", "c", "assistant", "已完成修改。", 3, 3),
    ]
    rows, skipped, _ = pair(steps, "orca")
    assert skipped == 1 and len(rows) == 1
    assert rows[0].title == QUESTION and rows[0].missing and not rows[0].body
