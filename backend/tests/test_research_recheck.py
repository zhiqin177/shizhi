"""Adversarially similar instructions and research, all content invented."""

import pytest
from library_support import answer_message, call, grant, sync, user_message, write_export
from test_reading_feed import detail, page
from test_research_readability import add_stored
from test_research_replay import offline

from app.core.config import OWNER
from app.models.library import Source
from app.repositories.owned import writing
from app.services import library, scheduler
from app.services.research import Message, digest, pair, question_only
from app.services.research_visibility import readable
from app.tools.conversations import extract_messages, signature
from app.tools.documents import ReadIssue

Q = "为什么车厢里的转写效果变差？"
A = "车厢噪声掩盖了部分辅音。"
PROCESS = "重启后如何恢复任务？"
LAST = "跨区备份有哪些限制？"
JOBS = [
    "那你继续修吧。",
    "请问一下，这个怎么样？",
    "请问一下，现在能继续吗？",
    "那你先跑一下测试，好吗？",
    "那你把接口接上，看看是否正常？",
    "请复核一下之前的测试",
    "之前的问题修好了吗？",
    "还有别的吗？",
    "还有什么？",
    "那接下来呢？",
    "那你再帮我复查一次吧。",
    "那你执行完再告诉我。",
    "麻烦看看另外的仓库。",
]
TECH = [
    PROCESS,
    "部署之后怎么回滚？",
    "把数据放在云端安全吗？",
    "测试脚本为什么会漏掉超时？",
    "那你把两组数据对比时如何控制误差？",
    "那延迟呢？",
    "请问一下，语音转写有什么限制？",
    "如果多副本都失败怎么办？",
    "收到确认消息后为什么会重复写入？",
    "测试脚本的超时和业务响应超时有什么区别？",
    "HEARTBEAT_OK 在协议中表示什么？",
]
MARKERS = [
    "NO_REPLY。",
    "收到。NO_REPLY",
    "收到，马上给你处理。",
    "好的，我继续查一下。",
    "**NO_REPLY**",
    "\x60HEARTBEAT_OK\x60",
    "[NO_REPLY]！",
    "我已经替你修改完了。",
    "收到，我先检查。",
]
USEFUL = [
    ("好的。\n结论：" + A, A),
    ("我先核对样本。\n**结论：**" + A, A),
    ("收到。" + A, A),
    ("我先列出条件。\n结论：" + A, A),
    ("好的，原因是" + A, "原因是" + A),
    ("好的产品会在扣款前列出费用。", "好的产品会在扣款前列出费用。"),
    ("收到回执后仍要校验轮次。", "收到回执后仍要校验轮次。"),
    ("NO_REPLY 表示无需发送通知。", "NO_REPLY 表示无需发送通知。"),
]


def trial(user, question, *answers):
    return call(user, "home/check", "POST", question=question, answers=list(answers))


@pytest.mark.parametrize("text", JOBS)
def test_context_cannot_make_an_instruction_a_question(text):
    assert not question_only(text, True)
    assert not readable(text, "") and not readable(text, A)


@pytest.mark.parametrize("text", TECH)
def test_concrete_technical_questions_are_not_tasks(text):
    assert question_only(text, True)
    assert readable(text, "") and readable(text, A)


@pytest.mark.parametrize("token", MARKERS)
def test_nonanswers_cannot_compete_with_real_evidence(user, token):
    assert trial(user, Q, token)["state"] == "searchable"
    assert trial(user, Q, token, A)["answer"] == A
    assert trial(user, Q, token, A, A + "还需要实测。")["state"] == "searchable"


@pytest.mark.parametrize(("answer", "lead"), USEFUL)
def test_intro_does_not_destroy_substantive_evidence(user, answer, lead):
    checked = trial(user, Q, answer)
    assert checked["state"] == "paired" and checked["answer"].startswith(lead)
    (key,) = add_stored(user, [(Q, answer)])
    (card,) = page(user, section="research")["items"]
    assert card["summary"].startswith(lead) and card["id"] == key
    assert detail(user, card["key"])["body"] == answer
    assert not user.calls and not user.accounts.calls


def test_original_export_reads_and_archive_stays_intact(user, tmp_path):
    prompts = [
        (Q, "好的。\n结论：" + A),
        *((x, "已完成。") for x in JOBS),
        (PROCESS, "**NO_REPLY**"),
        (LAST, "跨区需要重新检查时延约束。"),
    ]
    events = [
        msg
        for i, (q, a) in enumerate(prompts, 1)
        for msg in [user_message(q, str(i)), answer_message(a, str(i))]
    ]
    path = write_export(tmp_path / "invented.json", events)
    initial = path.read_bytes()
    source = grant(user, "orca_export", path)
    metrics = sync(user, source)
    assert metrics["added"] == 3 and metrics["filtered"] == len(JOBS)
    assert call(user, "library")["total"] == 3
    assert call(user, "library", readable_only=True, missing=True)["total"] == 1
    result = {r["title"]: r for r in page(user, section="research")["items"]}
    assert set(result) == {Q, PROCESS, LAST}
    assert result[Q]["summary"].startswith(A)
    assert result[PROCESS]["missing"] and not result[PROCESS]["summary"]
    assert detail(user, result[Q]["key"])["body"] == prompts[0][1]
    assert sync(user, source)["checked"] == 0 and path.read_bytes() == initial


@pytest.mark.parametrize("prior", [5, 6, None])
def test_old_and_new_cursors_resume_on_the_same_unwritten_question(paths, tmp_path, monkeypatch, prior):
    # v5 and v6 did not count PROCESS. In v7 the same offset points to a
    # different question. Seed a literal old checkpoint, not the new parser.
    events = [
        user_message(PROCESS, "1"),
        answer_message("从最后一个已保存节点恢复。", "1"),
        user_message(Q, "2"),
        answer_message(A, "2"),
        user_message(LAST, "3"),
    ]
    path = write_export(tmp_path / "fixed.json", events)
    key = digest("orca_export", path.name)
    with offline(paths) as u:
        src = grant(u, "orca_export", path)
        if prior:
            with writing(u.client.app.state.db) as db:
                row = db.get(Source, src["id"])
                sig, ts = signature(path)
                messages = extract_messages(events[2:4], key, "orca", ts, pytest.fail)
                (known,) = pair(messages, "orca", legacy_cursor=True)[0]
                assert known.title == Q and known.body == A
                assert library.put_research(db, OWNER, row, known) == "added"
                row.checkpoint = {key: dict(qa=prior, signature=sig, grant=row.version, next=1)}
        old = library.put_research
        seen = []

        def stop(db, owner, source, turn, **kwargs):
            seen.append(turn.title)
            if turn.title == LAST:
                raise ReadIssue("interrupted")
            return old(db, owner, source, turn, **kwargs)

        with monkeypatch.context() as m:
            m.setattr(library, "put_research", stop)
            m.setattr(scheduler, "RESEARCH_PAGE", 1)
            sync(u, src, "interrupted")
        assert seen == ([LAST] if prior else [PROCESS, Q, LAST])
        with u.client.app.state.db() as db:
            saved = db.get(Source, src["id"]).checkpoint[key]
            assert (saved["qa"], saved["next"]) == ((prior, 1) if prior else (9, 2))
    with offline(paths) as u:
        stats = sync(u, src)
        assert stats["added"] == 1 and stats["duplicates"] == 0
        assert {r["title"] for r in call(u, "library")["items"]} == (
            {Q, LAST} if prior else {Q, PROCESS, LAST}
        )
        assert sync(u, src)["checked"] == 0


def test_progress_only_and_competing_real_answers_are_still_conservative():
    def row(*answers):
        return pair(
            [Message("t", "q", "user", Q, 1, 1)]
            + [Message("t", str(i), "assistant", a, i, i) for i, a in enumerate(answers, 2)],
            "orca",
        )[0][0]

    for s in [
        "好的，我稍后继续检查。",
        "收到，我会继续检查。",
        "好的。请看下面的结论。",
        "我正在检查，请稍候。",
    ]:
        assert row(s).missing and not row(s).body
    assert row("收到。" + A, "结论：结果不一致。").missing == "ambiguous"


def test_legacy_short_requests_are_available_in_archive_but_not_standalone_research(user):
    rows = [
        ("举个例子", "例如上面的情况。"),
        ("目前进展怎么样了？", "正在处理。"),
        (PROCESS, "**NO_REPLY**"),
        ("那多副本呢？", A),
    ]
    ids = add_stored(user, rows)
    before = [call(user, "library/" + key) for key in ids]
    assert not question_only("目前进展怎么样了？", True)
    assert call(user, "library", q="举个例子")["total"] == 1
    assert not call(user, "library", readable_only=True, q="举个例子")["items"]
    items = page(user, section="research")["items"]
    assert [r["id"] for r in items] == ids[2:]
    assert items[0]["missing"] == "incomplete" and not items[0]["summary"]
    assert detail(user, items[0]["key"])["body_kind"] == "missing"
    assert [call(user, "library/" + key) for key in ids] == before
