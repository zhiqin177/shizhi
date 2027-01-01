"""Synthetic Orca turns, including old stored rows. No real application or account."""

import sqlite3
from contextlib import closing

import pytest
from library_support import answer_message, call, consent, grant, sync, user_message, write_export
from sqlalchemy import func, select
from test_brief_issues import NOON, publish
from test_brief_issues import timeline as timeline
from test_reading_feed import dates, detail, page
from test_research import make_orca, mock_native
from test_research_replay import offline

from app.core.config import OWNER
from app.models.briefs import Issue, IssueLine
from app.models.library import Edition, Entry, Origin, Source, now_ms
from app.repositories.owned import writing
from app.services import library, scheduler
from app.services.research import Message, Research, digest, pair, question_only
from app.tools.conversations import extract_messages, signature
from app.tools.documents import ReadIssue

TASK = "你要重新配置的是哪个队列？如果是在某个工具里用的，也可以直接告诉我工具名或发截图。"
QUESTION = "为什么队列重试会造成重复投递？"
ANSWER = "异步任务重试时没有核对幂等标记，同一条消息可能被执行两次。"
MAIL = (
    "──── From: ORCA_SESSION_ID:fictional (handoff) ────\n"
    "Subject: 验证\n需要继续验证哪台演示设备？\n"
    "[Reply: orca orchestration reply --id fictional]"
)


@pytest.mark.parametrize(
    "text",
    [
        TASK,
        "您要重新配置的是哪个测试通道？",
        "要重启的是哪台服务器？",
        "你希望我把报告发到哪个工作区？",
        "我已把文档保存好了，还需要我继续处理吗？",
        "你是指哪一份配置文件？",
        "你说的是哪个应用？可以把截图发给我吗？",
        "请你告诉我具体的应用名，或者发一张截图可以吗？",
        "你要直接改还是先看预览？",
        "你要我现在继续吗？",
        MAIL,
        "[Agent mail. Status never wakes: do you need help?]",
        "[Reply: orca orchestration reply --id fictional]\n接下来该检查哪个文件？",
    ],
)
def test_coordination_is_not_research_even_with_context(text):
    assert not question_only(text)
    assert not question_only(text, context=True)


@pytest.mark.parametrize(
    "text",
    [
        "怎样配置队列才能避免消息丢失？",
        "重新配置服务为什么会导致短时中断？",
        "哪款工具适合给低视力用户标注截图？",
        "为什么用户会反复请求截图？",
        "我们应该选哪个云服务才能降低读取延迟？",
        "你推荐使用哪个协议传输语音？",
        "应用名与商标有什么区别？",
        "任务队列的状态机如何设计？",
        "如何判断是哪个队列造成重复投递？",
        "你认为哪台服务器能处理更多请求？",
        "为什么 Orca 的工作记录会混入简报？",
    ],
)
def test_technical_question_is_preserved(text):
    assert question_only(text) == text


def test_mixed_question_discards_only_coordination_and_keeps_followup():
    assert question_only(TASK + QUESTION) == QUESTION
    assert question_only(QUESTION + TASK) == QUESTION
    assert question_only("那多副本呢？", context=True) == "那多副本呢？"


def test_replies_never_become_titles_and_clarification_does_not_compete_with_answer():
    def messages(*rows):
        return [Message("local", str(i), role, text, i, i) for i, (role, text) in enumerate(rows, 1)]

    reply = ("assistant", TASK)
    question = ("user", QUESTION)
    assert not pair(messages(reply), "orca")[0]
    assert not pair(messages(("user", TASK)), "orca")[0]
    (prompt,) = pair(messages(question, reply), "orca")[0]
    assert prompt.title == QUESTION and prompt.missing == "incomplete" and not prompt.body
    (prompt,) = pair(messages(question, reply, ("assistant", ANSWER)), "orca")[0]
    assert prompt.body == ANSWER and not prompt.missing
    (prompt,) = pair(messages(question, ("user", TASK), ("assistant", ANSWER)), "orca")[0]
    assert not prompt.body and prompt.missing == "no_answer"
    (prompt,) = pair(messages(question, ("assistant", ANSWER), ("assistant", "另一份答复。")), "orca")[
        0
    ]
    assert prompt.missing == "ambiguous"


def test_native_role_columns_remain_distinct_and_unmodified(user, tmp_path, monkeypatch):
    path = make_orca(tmp_path / "fictional.sqlite")
    rows = [
        ("assistant", TASK),
        ("user", QUESTION),
        ("assistant", TASK),
        ("assistant", ANSWER),
        ("user", MAIL),
        ("assistant", "任务已执行。"),
        ("user", TASK),
        ("assistant", "请先核对配置。"),
        ("user", "如何选择本地消息队列？"),
        ("assistant", TASK),
    ]
    with closing(sqlite3.connect(path)) as db, db:
        for i, (role, text) in enumerate(rows, 1):
            db.execute("UPDATE messages SET role=? WHERE id=?", (role, i))
            # Fill the other column too, to catch accidentally reading both.
            db.execute(
                "UPDATE messages_fts SET user_text=?,assistant_text=? WHERE rowid=?",
                (
                    text if role == "user" else "错误列是什么？",
                    text if role == "assistant" else "错误列。",
                    i,
                ),
            )
    original = path.read_bytes()
    mock_native(monkeypatch, "orca", path)
    stats = sync(user, grant(user, "orca"))
    assert stats["filtered"] == 2 and stats["added"] == 2 and stats["missing"] == 1
    saved = call(user, "library", source="orca")["items"]
    assert {x["title"]: x["excerpt"] for x in saved} == {QUESTION: ANSWER, "如何选择本地消息队列？": ""}
    assert path.read_bytes() == original and not user.accounts.calls and not user.calls


def add_stored(t, rows, at=None):
    """Import already classified records to simulate data from earlier versions."""
    at = at or now_ms()
    ids = []
    with writing(t.state.db) as db:
        source = Source(owner_id=OWNER, kind="orca", label="虚构资料", identity=digest("demo", at))
        db.add(source)
        db.flush()
        for i, (title, body) in enumerate(rows):
            record = Research("local", str(i), title, body, "" if body else "no_answer", at - i)
            assert library.put_research(db, OWNER, source, record) == "added"
            db.flush()
            item = db.scalar(select(Entry).where(Entry.owner_id == OWNER, Entry.title == title))
            ids.append(item.id)
            item.created_at = item.updated_at = at
            for model in (Edition, Origin):
                db.scalar(select(model).where(model.entry_id == item.id)).created_at = at
    return ids


LEGACY = [
    (QUESTION, ANSWER),
    (TASK, ""),
    ("如何测量消息时延？", ""),
    ("不同队列该怎么选？", TASK),
    ("要重启的是哪台服务器？", "请选实验站点的虚构服务器。"),
    ("下一阶段要做什么？", "已经安排下一轮测试了。"),
    ("怎样核算重复率？", "正在为你核对。"),
    ("排队时延取决于什么？", "可用处理容量和待处理请求的数量。"),
]


def test_existing_data_filtered_before_pagination_calendar_and_neighbors(user):
    ids = add_stored(user, LEGACY)
    first = page(user, limit=1)
    second = page(user, cursor=first["next_cursor"], limit=1)
    third = page(user, cursor=second["next_cursor"], limit=1)
    assert [x["id"] for x in first["items"] + second["items"] + third["items"]] == [
        ids[0],
        ids[2],
        ids[-1],
    ]
    assert not third["next_cursor"] and not first["items"][0]["day_end"]
    assert sum(d["count"] for d in dates(user)["days"]) == 3
    one = detail(user, "entry:" + ids[0], snapshot=first["snapshot"])
    two = detail(user, one["next"]["key"], snapshot=first["snapshot"])
    three = detail(user, two["next"]["key"], snapshot=first["snapshot"])
    assert two["item"]["id"] == ids[2] and two["previous"]["key"] == one["item"]["key"]
    assert three["item"]["id"] == ids[-1] and three["previous"]["key"] == two["item"]["key"]
    assert one["previous"] is None and three["next"] is None
    detail(user, "entry:" + ids[1], 404, snapshot=first["snapshot"])
    page(user, 404, anchor="entry:" + ids[1], snapshot=first["snapshot"])
    anchored = page(user, anchor="entry:" + ids[2], snapshot=first["snapshot"])
    assert anchored["items"][0] == two["item"] == second["items"][0]
    assert {x["id"] for x in page(user, section="research")["items"]} == {ids[0], ids[2], ids[-1]}
    (pending,) = page(user, q="测量消息")["items"]
    assert pending["missing"] == "no_answer" and pending["summary_kind"] == "missing"
    assert not page(user, q="重新配置")["items"]
    assert call(user, "library")["total"] == len(LEGACY)
    for uid, (title, body) in zip(ids, LEGACY, strict=True):
        stored = call(user, "library/" + uid)
        assert stored["title"] == title and stored["body"] == body and len(stored["versions"]) == 1
    assert not user.calls and not user.accounts.calls


def test_manual_completion_reappears_without_rewriting_the_original(user):
    (key,) = add_stored(user, [(QUESTION, "")])
    route = "library/" + key
    assert page(user)["items"][0]["missing"] == "no_answer"
    original = call(user, route)
    call(user, route, "PATCH", **consent(original), body=ANSWER)
    (item,) = page(user)["items"]
    assert item["id"] == key and item["corrected"] and not item["missing"]
    assert detail(user, item["key"])["body_kind"] == "manual"
    assert len(call(user, route)["versions"]) == 2


def test_live_and_new_issues_filter_while_frozen_older_issues_stay_intact(timeline):
    t = timeline
    ids = add_stored(t, LEGACY, t.now - 1000)

    def check(**scope):
        data = call(t, "briefs", **scope)
        assert data["total"] == 3
        assert {row["title"] for row in data["items"]} == {LEGACY[i][0] for i in (0, 2, -1)}
        assert {row["title"] for row in data["items"] if row["missing"]} == {LEGACY[2][0]}

    check()
    assert publish(t, NOON) == 1
    check(cutoff=NOON)
    with writing(t.state.db) as db:
        assert db.scalar(select(func.count()).select_from(IssueLine)) == 3
        issue = db.scalar(select(Issue))
        # Older releases kept a line for every version. Reading must not alter that snapshot.
        for i, uid in enumerate([ids[1], *ids[3:-1]], 3):
            edition = db.scalar(select(Edition).where(Edition.entry_id == uid))
            db.add(
                IssueLine(
                    owner_id=OWNER, issue_id=issue.id, edition_id=edition.id, kind="entry", position=i
                )
            )
    for _ in range(2):
        old = call(t, "briefs", cutoff=NOON)
        assert old["total"] == len(LEGACY)
        assert {item["title"] for item in old["items"]} == {title for title, _ in LEGACY}
        assert {item["title"] for item in old["items"] if item["missing"]} == {TASK, LEGACY[2][0]}
    assert call(t, "library")["total"] == len(LEGACY)
    with t.state.db() as db:
        for model in (IssueLine, Entry, Edition, Origin):
            assert db.scalar(select(func.count()).select_from(model)) == len(LEGACY)
    assert not t.state.accounts.calls


@pytest.mark.parametrize("section", ["all", "research"])
def test_unanswered_keeps_source_version_and_same_status_without_a_scope(user, section):
    (key,) = add_stored(user, [(QUESTION, "")])
    result = page(user, section=section)
    (row,) = result["items"]
    assert row["key"] == "entry:" + key and row["source"] == "orca"
    assert row["missing"] == "no_answer" and row["summary_kind"] == "missing"
    for scope in ({}, {"section": section, "snapshot": result["snapshot"]}):
        opened = detail(user, row["key"], **scope)
        assert opened["item"] == row and opened["body_kind"] == "missing" and not opened["body"]
        proof = opened["entry_evidence"]
        assert proof["title"]["kind"] == "original" and proof["body"]["kind"] == "missing"
        assert proof["title"]["edition_id"] == proof["body"]["edition_id"]
        (source,) = proof["sources"]
        assert source["source"] == "orca" and source["relation"] != "supports"


@pytest.mark.parametrize(("old", "writer"), [(True, 5), (False, 6), (False, 7), (False, 8), (False, 9)])
def test_resume_uses_the_saved_parser_without_replaying_any_committed_turn(
    paths, tmp_path, monkeypatch, old, writer
):
    rows = [
        user_message(TASK, "step"),
        answer_message("演示队列一。", "step"),
        user_message(QUESTION, "one"),
        answer_message(ANSWER, "one"),
        user_message("怎样规划队列分区？", "two"),
        answer_message("先要核对不同键下的消息量。", "two"),
    ]
    path = write_export(tmp_path / "fictional.json", rows)
    key = digest("orca_export", path.name)
    with offline(paths) as user:
        source = grant(user, "orca_export", path)
        if old:
            with writing(user.client.app.state.db) as db:
                record = db.get(Source, source["id"])
                sig, stamp = signature(path)
                turns = extract_messages(rows[:2], key, "orca", stamp, pytest.fail)
                (earlier,) = pair(turns, "orca", legacy_cursor=True)[0]
                assert earlier.title == TASK
                assert library.put_research(db, OWNER, record, earlier) == "added"
                record.checkpoint = {key: dict(qa=5, signature=sig, grant=record.version, next=1)}

    seen = []
    collect = library.put_research

    def interrupt(db, owner, origin, turn, **kw):
        seen.append(turn.title)
        if len(seen) == 2:
            raise ReadIssue("interrupted")
        return collect(db, owner, origin, turn, **kw)

    with offline(paths) as user:
        with monkeypatch.context() as patch:
            if writer in (6, 7, 8):
                patch.setattr(scheduler, "RESEARCH_CURSOR_VERSION", writer)
            patch.setattr(scheduler, "RESEARCH_PAGE", 1)
            patch.setattr(library, "put_research", interrupt)
            sync(user, source, "interrupted")
        assert seen == [QUESTION, "怎样规划队列分区？"]
        with user.client.app.state.db() as db:
            cursor = db.get(Source, source["id"]).checkpoint[key]
            assert (cursor["qa"], cursor["next"]) == ((5, 2) if old else (writer, 1))
    with offline(paths) as user:
        done = sync(user, source)
        assert done["added"] == 1 and not done["duplicates"] and not done["updated"]
        assert call(user, "library")["total"] == (3 if old else 2)
        assert {x["title"] for x in page(user)["items"]} == {QUESTION, "怎样规划队列分区？"}
        assert sync(user, source)["checked"] == 0
