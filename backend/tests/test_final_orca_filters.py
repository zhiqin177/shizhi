"""Historical Orca material selected at read time. Only synthetic, local data."""

import pytest
from library_support import answer_message, call, grant, sync, user_message, write_export
from sqlalchemy import event
from test_reading_feed import dates, detail, page
from test_research_readability import ANSWER, QUESTION, add_stored
from test_research_replay import offline

from app.models.library import Source
from app.services import library, scheduler
from app.services.research import digest
from app.services.research_visibility import readable
from app.tools.documents import ReadIssue

TARGET = "你要重新配置哪个服务？方便发一张截图吗？"
STATUS = "刚才的测试跑完了吗"
RECOVERY = "重启后如何恢复未写入的记录？"
CONFIG = "修改配置后如何确保服务不中断？"
WORK = (
    TARGET,
    STATUS,
    "你要重新配置的是哪个程序？请发截图并说明应用名称。",
    "请继续在测试分支补齐演示功能，完成回归检查。",
    "请继续在示例分支补齐日历功能，并完成回归检查。",
    "你要重新配置的是哪个应用？方便给我看一下截图吗？",
    "能不能再发一张报错截图？",
    "你是要我现在继续验证吗？",
    "你想让我怎么处理这份报告，先归档还是直接导出？",
    "请确认一下这条修改是否已经完成。",
    "你能否先重新跑一下刚才失败的用例？",
    "这次的修改完成了吗？",
    "测试是否已经通过了？",
    "汇报一下项目进度。",
    "这个功能实现到什么程度？",
    "请复测一下，看看是否还有问题。",
    "你听懂我说的话了吗？",
    "你可以帮我打开文件吗？",
    "请把《为什么会丢失记录》发给我。",
)


@pytest.mark.parametrize("text", WORK)
def test_work_prompts_and_replies_do_not_supply_research(text):
    assert not readable(text, "")
    assert not readable(text, ANSWER)
    assert not readable(QUESTION, text)


@pytest.mark.parametrize("reply", ["任务已完成。", "已执行。", "测试通过了！", "done"])
def test_short_receipts_are_not_explanations(reply):
    assert not readable(QUESTION, reply)
    assert readable(QUESTION, reply + ANSWER)


@pytest.mark.parametrize(
    "text",
    [
        RECOVERY,
        CONFIG,
        "重启后，队列怎么判断任务是否已经完成？",
        "启动脚本执行后如何检查进程状态？",
        "怎样判断哪个服务导致截图保存失败？",
        "你说的是哪个版本，和上个版本有何区别？",
        "你要修改哪个配置才能避免服务中断？",
        "怎样度量测试进度？",
        "进度条为什么会卡在最后一步？",
        "完成率与正确率有什么区别？",
        "为什么需要发送截图？",
        "那多副本呢？",
        "应用名与商标有什么区别？",
        "如果在某个应用里用，如何避免上传截图时泄露个人信息？",
        "继续补齐功能并完成回归测试，成本会增加多少？",
    ],
)
def test_unanswered_research_and_explanations_survive(text):
    assert readable(text, "")
    assert readable(text, ANSWER)
    assert readable(text, ANSWER + TARGET)


def test_read_filter_precedes_calendar_and_navigation_and_preserves_originals(user):
    rows = [
        (STATUS, ""),
        (RECOVERY, ""),
        (TARGET, ANSWER),
        (QUESTION, TARGET),
        (CONFIG, ANSWER),
        ("队列多久重试一次？", "任务已完成。"),
    ]
    ids = add_stored(user, rows)
    stored = [call(user, "library/" + uid) for uid in ids]
    writes = []
    engine = user.state.db.kw["bind"]

    def watch(conn, cursor, sql, *args):
        if sql.lstrip().lower().startswith(("insert ", "update ", "delete ")):
            writes.append(sql.split()[0])

    event.listen(engine, "before_cursor_execute", watch)
    try:
        first = page(user, section="research", limit=1)
        second = page(user, section="research", limit=1, cursor=first["next_cursor"])
        assert not second["next_cursor"]
        scope = dict(section="research", snapshot=first["snapshot"])
        assert sum(day["count"] for day in dates(user, **scope)["days"]) == 2
        assert not page(user, q="刚才的测试")["items"]
        left, right = first["items"][0], second["items"][0]
        assert [left["id"], right["id"]] == [ids[1], ids[4]]
        assert left["missing"] == "no_answer" and left["summary_kind"] == "missing"
        pending = detail(user, left["key"], **scope)
        assert pending["previous"] is None and pending["next"]["key"] == right["key"]
        proof = pending["entry_evidence"]
        assert proof["body"]["kind"] == "missing"
        assert proof["title"]["edition_id"] == proof["body"]["edition_id"]
        (source,) = proof["sources"]
        assert source["source"] == "orca" and source["relation"] != "supports"
        end = detail(user, right["key"], anchor=left["key"], **scope)
        assert end["previous"]["key"] == left["key"] and end["next"] is None
        assert end["return_key"] == left["key"] and end["body"] == ANSWER
        detail(user, "entry:" + ids[2], 404, **scope)
        page(user, 404, anchor="entry:" + ids[0], **scope)
    finally:
        event.remove(engine, "before_cursor_execute", watch)
    assert not writes and not user.accounts.calls and not user.calls
    assert call(user, "library")["total"] == len(rows)
    assert stored == [call(user, "library/" + uid) for uid in ids]


@pytest.mark.parametrize("writer", [6, 7, 8, 9])
def test_resume_still_counts_a_hidden_step(paths, tmp_path, monkeypatch, writer):
    rows = [
        user_message(STATUS, "step"),
        answer_message("虚构的进度回执。", "step"),
        user_message(QUESTION, "next"),
        answer_message(ANSWER, "next"),
    ]
    path = write_export(tmp_path / "fictional.json", rows)
    key = digest("orca_export", path.name)
    put = library.put_research
    attempted = []

    def stop_after_first(db, owner, source, turn, **kw):
        attempted.append(turn.title)
        if len(attempted) == 2:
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
            patch.setattr(library, "put_research", stop_after_first)
            sync(user, source, "interrupted")
        assert attempted == [STATUS, QUESTION]
        assert not page(user)["items"] and call(user, "library")["total"] == 1
        with user.client.app.state.db() as db:
            saved = db.get(Source, source["id"]).checkpoint[key]
            assert (saved["qa"], saved["next"]) == (writer, 1)
    with offline(paths) as user:
        done = sync(user, source)
        assert done["added"] == 1 and not done["duplicates"] and not done["updated"]
        assert call(user, "library")["total"] == 2
        (current,) = page(user)["items"]
        assert current["title"] == QUESTION and current["summary"] == ANSWER
        assert sync(user, source)["checked"] == 0
