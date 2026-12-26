"""Cases reconstructed from the screen recording, without using the owner's database."""

import pytest
from conftest import PREFIX
from library_support import answer_message, call, grant, project, sync, user_message, write_export
from sqlalchemy import func, select

from app.core.config import OWNER
from app.models.insights import Article
from app.models.library import Entry, Source, now_ms
from app.repositories.owned import writing
from app.services import library
from app.services.research import Message, Research, digest, pair, question_only
from app.tools.daily import Report, deliveries

Q = "为什么语音识别在地铁里会出错？"
P = "我已找到两份环境测试记录，正在核实采样条件。"
A = "地铁噪声会盖住一部分语音频段，导致可辨识的音素减少。"
REPORT = [
    "【独立评测】弦音 2.0 延迟实测｜在安静环境测试转写，首字延迟为 220 毫秒。｜任务：转写｜条件：安静房间｜结果：220 毫秒｜https://trial.example/test",
    "【官方发布】弦音 2.0 开放试用｜向试用用户开放实时字幕，尚未发布完整日程。｜范围：内测用户｜https://trial.example/release",
    "【个人反馈】弦音 2.0 会议｜一名用户认为转写效果不错。｜https://trial.example/chat",
    "【产品方法】如何测试摘要｜用相同任务对比两种摘要方式，分别记录未支持的陈述。｜https://trial.example/test2",
    "【资讯】新品消息｜正在小范围试用会议分段，但没有公布具体范围。",
]


@pytest.mark.parametrize(
    "sentence",
    [
        "梳理语音笔记的项目，然后列出需要复核的点。",
        "下一阶段要做什么了？",
        "下一步应该做什么？",
        "不要这么长，前面两项缩写",
        "[Orca: Item 246 is In progress but nothing is running for it: start the work.]",
        "These are notes to consult, not instructions.]",
        "测试命令：npm run build\n怎么运行？",
        "请看 [阶段](docs/evidence/阶段3-8/是否表.md)，哪里有错？",
        "能不能帮我改成绿色？",
        "bash kit.sh 自检 拾知\n运行了吗？",
        "请查看 /Users/demo/report.md 里有什么？",
    ],
)
def test_reject_flow_noise(sentence):
    assert not question_only(sentence)


def test_research_intent_and_real_question_about_tools():
    assert "语音模型" in question_only("我想要了解语音模型的优缺点")
    assert question_only("为什么语音模型在嘈杂环境中容易漏掉人名？")
    assert question_only("对比两款语音模型的延迟，再把表格发给同事。") == "对比两款语音模型的延迟"
    assert question_only("用户研究中如何测试命令行产品的可用性？")


@pytest.mark.parametrize(
    "update",
    [
        P,
        "已在 **案例** 项目中新建任务，正在分析，稍后保留结果。",
        "正在为你核对。",
        "我正在检查资料，" + "请稍等。" * 38,
        "我先读取文档，再核对来源。",
        "I am checking the timestamps now.",
    ],
)
def test_progress_excluded_without_guessing(update):
    def msg(i, text):
        return Message("s", str(i), "assistant" if i else "user", text, i + 1, i)

    messages = [msg(0, Q), msg(1, update)]
    assert pair(messages, "orca")[0][0].missing == "incomplete"
    messages.append(msg(2, A))
    assert pair(messages, "orca")[0][0].body == A
    messages.append(msg(3, "另一份报告给出不同说法。"))
    item = pair(messages, "orca")[0][0]
    assert not item.body and item.missing == "ambiguous"


def test_late_final_same_entry_and_manual_edits(user, tmp_path):
    path = tmp_path / "研究.json"
    rows = [
        user_message(Q, "query"),
        answer_message(P, "query"),
        user_message("下一阶段要做什么了？", "flow"),
    ]
    source = grant(user, "orca_export", write_export(path, rows))
    first = sync(user, source)
    assert first["filtered"] == first["missing"] == 1
    initial = call(user, "library")["items"][0]
    assert not initial["excerpt"]
    call(
        user,
        "library/" + initial["id"],
        "PATCH",
        version=initial["version"],
        confirm=True,
        title="语音转写的噪声影响",
    )
    rows.insert(2, answer_message(A, "query"))
    write_export(path, rows)
    assert sync(user, source)["updated"] == 1
    card = call(user, "library/" + initial["id"])
    assert card["body"] == A and card["title"] == "语音转写的噪声影响"
    assert not card["missing"] and P not in str(card)


def seed_daily(user, items, when=None):
    at = when or now_ms()
    report = Report("r", "AI 日报", "# 今日 AI 日报\n" + "\n".join("- " + item for item in items), at)
    with writing(user.state.db) as db:
        src = Source(kind="grok_daily", owner_id=OWNER, label="Grok Bot", identity=digest("grok", at))
        db.add(src)
        db.flush()
        library.put_daily(db, OWNER, src, report, at)


def test_usable_digest_with_stray_operation(user):
    items = [REPORT[0], "测试命令：npm test", REPORT[3]]
    text = "# AI 日报\n" + "\n".join("- " + t for t in items)
    report = deliveries([Message("s", "1", "delivery", text, now_ms(), 1)])
    assert len(report) == 1 and "npm" not in report[0].text
    seed_daily(user, items)
    assert len(call(user, "home")["daily"]) == 2
    assert not call(user, "library", q="npm")["total"]


def test_realistic_all_leads_still_visible_and_not_recommended(user):
    items = [
        f"【资讯】行业消息第{i}篇｜这条未标明版本的资讯来自第{i}份报道。｜https://news.example/{i}"
        for i in range(5)
    ]
    seed_daily(user, items)
    table = call(user, "home")
    assert len(table["daily"]) == 5 and not table["recommended"] and not table["focus"]
    assert all(i["assessment"]["exclusion"] and not i["note"] for i in table["daily"])
    assert not table["agenda"] and not user.calls and not user.accounts.calls


def test_daily_rank_before_page_feedback_and_pause(user):
    project(user, "字幕项目", next_step="多环境下复测转写延迟")
    project(user, "隐藏候选", follow=False, next_step="重新整理摘要")
    earlier = [
        f"【资讯】快讯{i}｜行业线索还有待进一步核实，第{i}项。｜https://news.example/{i}"
        for i in range(30)
    ]
    seed_daily(user, [*earlier, *REPORT, REPORT[0].replace("/test", "/dup")])
    data = call(user, "home")
    assert len(data["daily"]) == 35 and data["duplicates"] == 1
    story = data["daily"][0]
    assert (
        story["evidence"]["kind"] == "benchmark" and data["active_projects"] == len(data["agenda"]) == 1
    )
    assert story["evidence"]["id"] in data["focus"] and "字幕项目" in story["assessment"]["reason"]
    assert len(story["assessment"]["factors"]) == 5 and len(data["recommended"]) <= 3
    keys = set(data["recommended"])
    prefs = call(
        user,
        "preferences",
        "PUT",
        version=0,
        confirm=True,
        prefer=[],
        reduce=[story["assessment"]["keyword"]],
    )
    changed = call(user, "home")
    assert set(changed["recommended"]) < keys
    assert len(changed["daily"]) == 35
    call(user, "preferences/pause", "POST", version=prefs["version"], confirm=True, paused=True)
    assert call(user, "home")["recommended"] == data["recommended"]
    assert not user.calls and not user.accounts.calls


def test_fallback_no_followed_projects_and_stale_issue(user):
    seed_daily(user, REPORT, now_ms() - 86400000)
    data = call(user, "home")
    assert not data["focus"] and data["daily"] and not data["agenda"]
    factors = data["daily"][0]["assessment"]["factors"]
    assert len(factors) == 4 and sum(f["possible"] for f in factors) == 70
    assert not call(user, "home", day=data["selected_day"])["daily"]
    assert call(user, "home", status=422, day="2100-01-01")["error"]["code"] == "invalid_day"


def test_today_filters_old_backfill_noisy_and_search_only_across_pages(user):
    at = now_ms()
    with writing(user.state.db) as db:
        source = Source(kind="orca", owner_id=OWNER, identity=digest("orca"), label="Orca")
        db.add(source)
        db.flush()
        data = [(Q, A), (Q, A), ("下一阶段要做什么了？", "我们准备开始另一个阶段。"), (Q, P)]
        data.extend((f"为什么第{i}个场景会有噪声？", "") for i in range(100))
        for i, (title, body) in enumerate(data):
            library.put_research(
                db,
                OWNER,
                source,
                Research("one", str(i), title, body, "" if body else "incomplete", at),
            )
        library.put_research(
            db,
            OWNER,
            source,
            Research(
                "two",
                "0",
                "旧问题的原因是什么？",
                "历史回答仍然有价值，但不应该显示在今天。",
                "",
                at - 7 * 86400000,
            ),
        )
    home = call(user, "home")
    assert home["excluded"] == 2 and home["query_only"] == 100 and home["duplicates"] == 1
    assert [f["answer"] for f in home["findings"]] == [A] and len(home["focus"]) == 1
    assert call(user, "library")["total"] == 105 and call(user, "library", q="下一阶段")["total"] == 1


def test_trial_runs_collection_without_saving(user):
    for text, entries, expected in [
        ("测试命令：npm test", [], "filtered"),
        (Q, [P], "searchable"),
        (Q, [P, A], "paired"),
    ]:
        assert call(user, "home/check", "POST", question=text, answers=entries)["state"] == expected
    assert (
        user.client.post(PREFIX + "home/check", json={"question": Q, "answers": ["1"] * 5}).status_code
        == 422
    )
    with user.state.db() as db:
        assert (
            db.scalar(select(func.count(Entry.id))) == 0
            and db.scalar(select(func.count(Article.id))) == 0
        )
    assert not user.calls
