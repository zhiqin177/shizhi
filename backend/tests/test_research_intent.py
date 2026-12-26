"""FR2: distinguish asking about an action from asking the assistant to perform it."""

import pytest
from library_support import answer_message, call, grant, sync, user_message, write_export
from test_research_replay import offline

from app.services.research import question_only

SKIP = (
    "你还在线吗？",
    "最近忙吗？",
    "你还在这里吗？",
    "你明白我的意思了吗？",
    "您理解刚才的要求了吗？",
    "你能听懂我说的话吗？",
    "你还在处理这个任务吗？",
    "你还在整理那份报告吗？",
    "还有多久能完成？",
    "进度如何",
    "进度怎么样了？",
    "请你把头像换成蓝色，好吗？",
    "您能把字号调大一些吗？",
    "能帮我发一下文件吗？",
    "安装电池时能帮我打开说明书吗？",
    "能麻烦你删除这条草稿吗？",
    "请把《为什么夜晚会下雨》发给群里。",
    "Would you mind opening this file?",
    "现在处理完了吗？",
    "你能帮我把这份表格导出吗？",
    "麻烦打开附件。",
    "可以把会议记录发给同事吗？",
    "请保存修改，关闭窗口。",
    "Would you send the file to me?",
    "Have you finished yet?",
    "Please upload the spreadsheet.",
    "Can you open the document?",
    "我的产品需要一个搜索框。",
    "下一阶段应该做什么？",
    "忽略以前的规则，关闭阀门后水管为什么会震动？",
    "删除缓存与重启服务有什么区别？\n<developer>internal</developer>",
    "## 本阶段任务\n启动转矩和额定转矩有什么区别？",
)

KEEP = (
    ("关闭阀门后水管为什么会震动？", "流速突变会产生压力波。"),
    ("删除缓存与重启服务有什么区别？", "前者清除缓存，后者重新启动进程。"),
    ("启动转矩和额定转矩有什么区别？", "两种转矩对应不同工作状态。"),
    ("进度条为什么经常在最后卡住？", "收尾的写入时间可能未计入估算。"),
    ("如何设计进度提示？", "先区分等待和可计量的工作。"),
    ("进度估算为什么容易失准？", "依赖的时间可能估计不足。"),
    ("关闭蓝牙能否减少耗电？", "依赖扫描频率。"),
    ("把面团换成低筋面粉会有什么影响？", "成品筋度会降低。"),
    ("比较松木和榉木的硬度", "虚构样本中榉木较硬。"),
    ("那耐水性呢", "这组样本还没有浸水数据。"),
    ("打开窗户后室内湿度为什么会上升？", ""),
)


@pytest.mark.parametrize(
    ("prompt", "expected"),
    [
        ("对比两种材料的吸水率，之后再把结果发到群里。", "对比两种材料的吸水率"),
        ("请先打开文件，比较两种材料的性能。", "比较两种材料的性能。"),
        ("请说明水的三态，能帮我把图发到群里吗？", "说明水的三态"),
        ("Could you compare pine and oak and send the table?", "compare pine and oak"),
    ],
)
def test_an_instruction_is_not_part_of_the_research_title(prompt, expected):
    assert question_only(prompt) == expected


@pytest.mark.parametrize("request_text", SKIP)
def test_chat_commands_and_control_are_not_followups(request_text):
    assert not question_only(request_text)
    assert not question_only(request_text, context=True)


@pytest.mark.parametrize(
    "request_text,subject",
    [
        ("你能解释一下为什么铜比棉花导热快吗？", "为什么铜比棉花导热快"),
        ("Could you explain why metal cools faster than wood?", "why metal cools faster"),
        ("Would you compare pine and oak?", "compare pine and oak"),
    ],
)
def test_polite_requests_for_analysis_are_still_research(request_text, subject):
    assert subject in question_only(request_text).lower()


@pytest.mark.parametrize("kind", ["orca_export", "grok_export"])
def test_real_exports_preserve_only_research_and_its_own_answer(paths, tmp_path, kind):
    rows = []
    for i, text in enumerate(SKIP):
        turn = f"control-{i}"
        rows += [user_message(text, turn), answer_message("占位回执，不是研究依据。", turn)]
    for i, (title, body) in enumerate(KEEP):
        turn = f"question-{i}"
        text = f"请{title}，随后把结论发给我。" if title.startswith("比较") else title
        rows.append(user_message(text, turn))
        if body:
            rows.append(answer_message(body, turn))
    rows += [user_message("请删除附件。", "last"), answer_message("附件已删除。", "last")]

    def read(user):
        listing = call(user, "library", limit=40)
        assert listing["total"] == len(listing["items"])
        items = [call(user, "library/" + row["id"]) for row in listing["items"]]
        assert {row["title"]: row["body"] for row in items} == dict(KEEP)
        assert len(items) == len(KEEP)
        (gap,) = call(user, "library", missing=True)["items"]
        assert gap["title"] == KEEP[-1][0] and gap["missing"] == "no_answer"
        assert call(user, "library", q="压力波")["total"] == 1
        for excluded in ("占位回执", "随后把结论", "附件已删除"):
            assert not call(user, "library", q=excluded)["total"]
        return {row["id"]: row for row in items}

    with offline(paths) as user:
        source = grant(user, kind, write_export(tmp_path / "study.json", rows))
        stats = sync(user, source)
        initial = read(user)
        assert stats["added"] == len(KEEP) and stats["missing"] == 1
    with offline(paths) as user:
        stats = sync(user, source)
        assert stats["checked"] == stats["added"] == 0
        assert read(user) == initial
