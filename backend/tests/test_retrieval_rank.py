"""Fictional documents only. Exercise the ranker separately from candidate recall."""

from dataclasses import replace

import pytest

from app.services.retrieval_rank import rank
from app.services.retrieval_types import Passage, Plan

FACT = Plan("防潮膜的回潮率实测如何？", "fact", (("防潮膜",), ("回潮率",)))
OUTLINE = replace(FACT, query="防潮膜回潮率测试提纲", intent="outline")
FINDING = "防潮膜 v2.0 在 12 ℃ 下实测未通过，回潮率为 6.3%。"
PROPOSAL = "防潮膜回潮率访谈提纲：计划实测，预计 5%，结果待补。"


def selected(plan, body, *, title="", **kwargs):
    result = rank(plan, title=title, body=body, **kwargs)
    assert 0 <= result.start < result.end <= len(body)
    assert result.end - result.start <= 320
    assert 0 < result.score <= 100
    return result, body[result.start : result.end]


@pytest.mark.parametrize("intro", ["甲" * 230, "ß🚉" * 280, "防潮膜简介。" * 100_000])
def test_long_preface_and_original_character_offsets(intro):
    body = "# 防潮膜\r\n" + intro + FINDING + "乙" * 450
    hit, passage = selected(FACT, body)
    assert hit.kind == "result"
    assert FINDING in passage


def test_no_cut_between_condition_negation_and_measurement():
    query = Plan("过滤介质", "fact", (("过滤介质",),))
    claim = "仅在干燥处，过滤介质实测未达到目标，回潮率为 6.3%。"
    for i in range(150, 530):
        _, passage = selected(query, "前" * i + claim + "尾" * 500)
        assert claim in passage, i


def test_chapter_scope_and_wrong_version():
    query = replace(FACT, must=("v2.0",))
    old = "防潮膜回潮率实测为 3%，通过。"
    body = f"# 防潮膜\n## v2.0\n### 现场\n实测回潮率为 6.3%，未通过。\n## v2.0.1\n{old}"
    hit, passage = selected(query, body, title="防潮膜 v2.0")
    assert hit.kind == "result"
    assert "6.3%" in passage and old not in passage


def test_do_not_stitch_two_sections_together():
    body = "# 优先级\n防潮膜调研\n# 染料\n回潮率实测偏高。"
    assert rank(FACT, title="汇总", body=body).end == 0


def test_nearest_section_overrides_parent_without_treating_decimal_reading_as_release():
    query = Plan("导出 v3.0", "fact", (("导出",),), ("v3.0",))
    title = "导出 v3.0"
    old = f"# {title}\n## v2.0\n实测导出失败。"
    for heading in ("", title):
        assert rank(query, title=heading, body=old).end == 0
        _, passage = selected(query, old + "\n## v3.0\n导出已通过。", title=heading)
        assert "已通过" in passage and "失败" not in passage
    _, reading = selected(query, f"# {title}\n## 当前环境\n导出实测耗时为 1.8 秒。", title=title)
    assert "1.8 秒" in reading
    assert rank(query, title=title, body=f"# {title}\n内存实测 50%。").end == 0


@pytest.mark.parametrize("version", ["v2.01", "v2.0.1", "v2.0-alpha", "v2.0b", "v22.0", "rv2.0"])
def test_literal_version_not_a_prefix_or_suffix(version):
    query = replace(FACT, must=("v2.0",))
    assert rank(query, title="", body=FINDING.replace("v2.0", version)).end == 0


@pytest.mark.parametrize("value", ["-12MB", "12Mb", "112MB", "0.12MB", "12MBps"])
def test_sign_unit_and_quantity_are_not_interchangeable(value):
    query = Plan("存储 12 MB", "fact", (("存储",),), ("12 MB",))
    _, passage = selected(query, f"存储实测 {value}。\n存储实测 12MB。")
    assert passage == "存储实测 12MB。"


def test_markdown_header_row_and_line_breaks_are_from_the_same_slice():
    table = "| 环境 | 回潮率 | 结果 |\r\n| :-- | --: | --- |\r\n| 12 ℃ | 6.3% | 未通过 |"
    body = "无关说明" * 100 + "\r\n## 防潮膜 v2.0 实验小结\r\n" + table + "\r\n"
    hit, passage = selected(replace(FACT, must=("v2.0",)), body)
    assert hit.kind == "result"
    assert table in passage


def test_table_version_row_beats_other_measurements():
    body = "## 防潮膜\n机型\t回潮率\t结论\nv10\t0%\t通过\nv1\t8%\t不通过"
    _, passage = selected(replace(FACT, must=("v1",)), body)
    assert "v1\t8%\t不通过" in passage


@pytest.mark.parametrize("missing", ["no_answer", "unlinked", "ambiguous"])
def test_empty_or_unassigned_answers_do_not_assert_evidence(missing):
    for body in ("", " ", "暂无回答。", "答：无关。"):
        assert rank(FACT, title=FACT.query, body=body, category="question", missing=missing) == Passage(
            0, 0, 0, "missing"
        )


def test_question_and_its_own_answer():
    qa = "问：防潮膜回潮率如何？\n答：未通过，实测 6.3%。"
    body = "问：染料合格吗？\n答：合格。\n" + qa + "\n问：还有哪些实验？"
    hit, passage = selected(FACT, body)
    assert hit.kind == "result"
    assert passage == qa
    stored, text = selected(FACT, "仅限室内。", title=FACT.query, category="question")
    assert stored.kind == "result" and text == "仅限室内。"
    assert rank(FACT, title=FACT.query, body="暂无回答。", category="question").end == 0


def test_same_material_for_different_requests():
    body = f"{PROPOSAL}\n{FINDING}"
    for query, expected in [(FACT, FINDING), (OUTLINE, PROPOSAL)]:
        _, passage = selected(query, body)
        assert passage == expected
        # Cross-document order must also change, even with repeated terms.
        docs = (PROPOSAL, FINDING, "防潮膜回潮率" * 300)
        ordered = sorted(docs, key=lambda text: rank(query, title="", body=text).score, reverse=True)
        assert ordered[0] == expected


@pytest.mark.parametrize(
    "pending",
    [
        "计划实测，待补结论。",
        "尚未实测，结果待定。",
        "拟于周五实测，目标值 6%。",
        "假设实测未通过怎么办？",
        "实测需要多久？",
        "传闻测试结果为 8%，未经证实。",
        "实测数据目前没有，尚无结论。",
        "计划下周实测，预计回潮率将降低至 6%。",
    ],
)
def test_intent_and_uncertainty_outrank_repeated_keywords(pending):
    future, _ = selected(FACT, "防潮膜回潮率" + pending)
    actual, _ = selected(FACT, FINDING)
    assert future.kind in {"discussion", "plan"}
    assert actual.kind == "result" and actual.score > future.score


def test_inherited_outline_does_not_turn_goals_into_measurements():
    doc = "## 防潮膜回潮率访谈提纲\n1. 准备 10g 样本。\n2. 实测数值。\n3. 结论如何？"
    hit, _ = selected(FACT, doc)
    assert hit.kind == "plan"


def test_compatible_synonym_beats_title_only_and_original_words_break_ties():
    query = Plan("接通时延", "fact", (("接通",), ("时延", "延迟")))
    scores = [
        rank(query, title="接通时延", body=doc).score
        for doc in ["接通时延实测 28ms。", "接通延迟实测 28ms。", "实测 28ms。"]
    ]
    assert scores[0] > scores[1] > scores[2] == 0
    assert (
        selected(query, "接通时延实测 28ms。", title="接通时延")[0].score
        > selected(query, "时延接通实测 28ms。", title="接通时延")[0].score
    )


@pytest.mark.parametrize(
    ("intent", "expected"),
    [
        ("method", "防潮膜回潮率检测步骤是先烘干再称重。"),
        ("decision", "防潮膜回潮率指标最终敲定为 4%。"),
        ("history", "当时的防潮膜回潮率回顾记录。"),
    ],
)
def test_other_intents(intent, expected):
    _, passage = selected(replace(FACT, intent=intent), f"{FINDING}\n{expected}")
    assert passage == expected


def test_conservative_outline_key_and_repost():
    title = "访谈提纲"
    body = "防潮膜  回潮率访谈提纲\n仅 12 ℃ 环境下是否通过？"
    first = rank(OUTLINE, title=title, body=body)
    copy = rank(OUTLINE, title=title + "（副本）", body=body.replace("  ", " ").replace("\n", "\r\n"))
    assert first.fold == copy.fold and 0 < len(first.fold) <= 64
    for other in ("仅 32 ℃", "仅 12 ℉", "不能在 12 ℃", "不低于 12 ℃"):
        assert rank(OUTLINE, title=title, body=body.replace("仅 12 ℃", other)).fold != first.fold
    reposts = [rank(FACT, title=prefix + "报告", body=FINDING) for prefix in ("【转载】", "【转发】")]
    assert reposts[0].fold and reposts[0].fold == reposts[1].fold


def test_same_title_never_collapses_independent_findings_or_counterevidence():
    for text in (FINDING, FINDING.replace("未通过", "通过"), FINDING.replace("6.3", "6.4")):
        hit, passage = selected(FACT, text, title="独立测试")
        assert not hit.fold
        assert hit.kind == "result"
        assert passage == text


@pytest.mark.parametrize("separator", ["\n", "。", "；"])
@pytest.mark.parametrize(
    ("plan", "other", "wanted"),
    [
        (Plan("支持复印", "fact", (("支持",), ("复印",))), "电脑实测不支持复印", "手机支持复印"),
        (Plan("不支持复印", "fact", (("不支持",), ("复印",))), "电脑支持复印", "手机不支持复印"),
        (Plan("T6 复印", "fact", (("复印",),), ("T6",)), "T7 复印实测失败", "T6 复印已通过"),
        (Plan("内存 6 GB", "fact", (("内存",),), ("6 GB",)), "内存实测 6 Gb", "内存 6 GB"),
    ],
)
def test_title_cannot_override_a_local_conflict(plan, other, wanted, separator):
    wrong = rank(plan, title=plan.query, body=other)
    assert wrong.end == 0
    for pair in [(other, wanted), (wanted, other)]:
        hit, passage = selected(plan, separator.join(pair), title=plan.query)
        assert hit.kind == "result"
        assert wanted in passage and other not in passage


def test_topical_question_and_unanswered_scope_do_not_fabricate_results():
    query = Plan("支持复印", "fact", (("支持",), ("复印",)))
    candidates = [
        rank(query, title="支持复印", body="另一项实测成功。"),
        rank(query, title="", body="问：手机支持复印吗？\n答：不支持。"),
        rank(query, title="是否支持复印？", body="", category="question"),
        rank(query, title="是否支持复印？", body="尚无答案。", category="question"),
        rank(query, title="支持复印", body="支持复印的实测计划尚未开始。"),
    ]
    assert all(hit.kind != "result" for hit in candidates)
    assert not candidates[0].end
    assert not candidates[2].end


def test_open_question_preserves_a_negative_answer_and_qualifier():
    plan = Plan("复印功能可用吗？", "fact", (("复印",),))
    body = "问：复印功能可用吗？答：本机不支持复印。但可远程打印。"
    result, passage = selected(plan, body)
    assert result.kind == "result"
    assert "不支持复印。但可远程打印。" in passage


def test_action_on_a_directory_is_not_an_outline():
    plan = Plan("离线备份", "fact", (("离线备份",),))
    outline = replace(plan, intent="outline")
    report = "# 迁移实测报告\n从准备到完成共登记四次。\n## 离线备份\n重命名目录后文件仍在。"
    draft = "# 访谈提纲\n离线备份最常用什么工具？"
    result, passage = selected(plan, report)
    assert result.kind == "result" and "文件仍在" in passage
    assert result.score > rank(plan, title="", body=draft).score
    assert rank(outline, title="", body=draft).score > rank(outline, title="", body=report).score


def test_only_contextual_question_can_use_the_already_scoped_entry():
    question = "它怎么样？"
    scoped = Plan(question, "fact", clarify="哪份资料？")
    assert selected(scoped, FINDING)[0].kind == "result"
    assert rank(Plan(question), title="", body=FINDING).end == 0


@pytest.mark.parametrize(
    ("literal", "actual"),
    [("支持", "不支持"), ("v2.0", "v2.0.1"), ("6 ms", "-6 ms")],
)
def test_artificial_boundary_does_not_create_a_literal(literal, actual):
    plan = Plan(literal, "fact", must=(literal,))
    for i in range(125, 490):
        hit = rank(plan, title="", body="甲" * i + actual + "乙" * 410)
        assert hit == Passage(0, 0, 0.0, "missing"), i


def test_republication_headers_and_same_source_fold_but_measurements_keep_their_place():
    plan = Plan("排气浓度", "fact", (("排气浓度",),))
    claim = "排气浓度实测，晴天读数为 12 mg。"

    def article(name, content):
        body = f"# {name}\n{content}"
        hit, excerpt = selected(plan, body, title=name)
        assert claim in excerpt or "阴天" in excerpt
        return hit

    title = "工厂读数"
    copies = [
        article(name, claim)
        for name in [
            "甲站转载：工厂读数",
            "【转载】工厂读数",
            "转发｜工厂读数",
            "工厂读数转载1",
            "工厂读数转载2",
        ]
    ]
    first = article(title, claim)
    independent = article(title, claim.replace("晴天", "阴天"))
    assert not first.fold and not independent.fold
    assert copies[0].fold and len({item.fold for item in copies}) == 1
    assert min(first.score, independent.score) > max(item.score for item in copies)

    source = "原文出处：环境年报\n"
    original = article(title, source + claim)
    attributed = article("【转发】" + title, source + claim)
    other_source = article(title, "原文出处：地方日报\n" + claim)
    assert original.fold == attributed.fold != other_source.fold
    assert original.score > attributed.score


def test_copy_key_keeps_punctuation_stance_order_and_numbers_beyond_quote():
    body = FINDING + "\n" + "背景。" * 140 + "\n甲组复核乙组，读数为 12 MB。"

    def key(material):
        hit, text = selected(FACT, material, title="【转载】检测报告")
        assert FINDING in text
        return hit.fold

    original = key(body)
    assert original
    for change in ["12 Mb", "13 MB", "12 MB！", "未达到 12 MB"]:
        assert key(body.replace("12 MB", change)) != original
    assert key(body.replace("甲组复核乙组", "乙组复核甲组")) != original


def test_outline_copy_keeps_its_numbered_edition():
    a = rank(OUTLINE, title="访谈提纲第 1 期", body=PROPOSAL)
    b = rank(OUTLINE, title="访谈提纲第 2 期", body=PROPOSAL)
    assert a.fold and b.fold and a.fold != b.fold


@pytest.mark.parametrize(
    "statement",
    [
        "安装申请在复核通过后三个工作日内处理。",
        "安装必须先完成授权，之后才可使用。",
        "取得许可才能安装。",
        "安装仅限管理员。",
        "安装时限已确定为下周五。",
        "安装原计划两天，实际测得六小时。",
    ],
)
def test_concrete_conditions_and_durations(statement):
    query = Plan("安装要求", "fact", (("安装",),))
    proposed = "安装时限拟为两天。"
    hit, text = selected(query, proposed + "\n" + statement)
    assert hit.kind == "result" and text == statement


@pytest.mark.parametrize(
    "statement",
    [
        "安装限时三个自然日，具体要求尚未确定。",
        "安装时限拟为两天。",
        "建议在两个工作日内安装。",
        "安装限制为三天的提案尚未确认。",
        "安装要在两个工作日内完成吗？",
        "安装最快需要三个工作日，尚未核实。",
        "尚未敲定安装期限。",
        "安装时间暂定两天。",
    ],
)
def test_possible_deadlines_do_not_count_as_confirmed(statement):
    hit, _ = selected(Plan("安装要求", "fact", (("安装",),)), statement)
    assert hit.kind in ("plan", "discussion")


def test_only_reposts_may_drop_a_standalone_distribution_counter():
    def repost(index, content=FINDING, *, source="设备通讯", suffix="刊次 {n}。"):
        title = f"抽检报告转载{index}"
        text = f"# {title}\r\n原文出处：{source}\r\n{content}\r\n{suffix.format(n=index)}"
        hit, passage = selected(FACT, text, title=title)
        assert content.split("\r\n")[0] in passage
        assert hit.fold and len(hit.fold) <= 64
        return hit.fold

    keys = {repost(i) for i in range(1, 6)}
    assert len(keys) == 1
    key = next(iter(keys))
    for term, change in [
        ("v2.0", "v2.1"),
        ("未通过", "通过"),
        ("12 ℃", "12 ℉"),
        ("6.3%", "6.4%"),
        ("12 ℃", "12  ℃"),
        ("未通过，", "未通过,"),
        ("v2.0", "V2.0"),
    ]:
        assert repost(3, FINDING.replace(term, change)) != key
    assert repost(2, source="计量周报") != key
    assert repost(1, FINDING + "\r\n现场复查认为读数偏高。") != key
    for marker in ["刊次 {n} 已更正。", "修订版 {n}。", "不适用刊次 {n}。", "刊次 {n}。\n不同意见。"]:
        assert repost(1, suffix=marker) != repost(2, suffix=marker)


def test_keep_business_issue_numbers_on_originals_and_outlines():
    for plan, title, text in [
        (FACT, "报告", "原文出处：原始公告\n" + FINDING),
        (OUTLINE, "防潮膜访谈提纲", PROPOSAL),
    ]:
        keys = [rank(plan, title=title, body=f"{text}\n刊次 {i}。").fold for i in [2, 3]]
        assert not any(keys) or len(set(keys)) == 2


def test_outline_only_collapses_cosmetic_spacing():
    title = "取样访谈提纲"
    text = "防潮膜  回潮率是否异常？\n只在高温下抽查？"
    first = rank(OUTLINE, title=title, body=text)
    reflow = rank(OUTLINE, title=title, body=text.replace("  ", " ").replace("\n", "\r\n\r\n"))
    assert first.fold and first.fold == reflow.fold
    for other in ("不只在高温下抽查？", "只在低温下抽查？", "只在高温下抽查。", "只在 30 ℃ 下抽查？"):
        assert rank(OUTLINE, title=title, body=text.splitlines()[0] + "\n" + other).fold != first.fold


@pytest.mark.parametrize(
    "subject,outcome",
    [
        ("断点备份", "断电重开后从上一条记录开始。"),
        ("文档迁移", "调整位置后跳至新路径。"),
        ("重复预订", "多次提交后仅保留一张订单。"),
        ("排查故障", "重置后复查各项均通过。"),
        ("停用通知", "关闭后再次查看已无新消息。"),
        ("离线查阅", "实测未找到目标条目。"),
    ],
)
def test_short_lead_and_observation_share_a_literal_span(subject, outcome):
    plan = Plan(f"{subject}会怎样", "fact", ((subject,),))
    body = subject + "。" + outcome
    hit, text = selected(plan, body)
    assert hit.kind == "result" and text == body
    assert hit.score > rank(plan, title="", body=f"{subject}操作提纲，拟进行核验。").score


@pytest.mark.parametrize(
    "sentence",
    [
        "加热耗电量为一点二千瓦时。",
        "热机后的启动延迟为四百毫秒。",
        "热机实测耗时未达到目标。",
        "热机后仍无法测温。",
    ],
)
def test_measured_or_negative_outcome_not_confused_with_absence_of_data(sentence):
    hit, text = selected(Plan("热", "fact", (("热",),)), sentence)
    assert hit.kind == "result" and text == sentence


@pytest.mark.parametrize(
    "sentence",
    [
        "加热耗电量拟为一点二千瓦时。",
        "加热耗电量为三千瓦时的说法缺少实测数据。",
        "加热耗时尚未做过实测。",
        "加热后能否自动断电，尚待演练。",
        "加热计划。拟用时四百毫秒，待验证。",
        "加热。另一个项目的实测耗时为十分钟。",
        "加热。会议室内共有二十人。",
        "加热。未作答。",
        "加热。湿度变化仍未确定。",
    ],
)
def test_weak_proposed_or_unanswered_text_cannot_become_a_finding(sentence):
    hit = rank(Plan("加热", "fact", (("加热",),)), title="", body=sentence)
    assert hit.kind != "result"


@pytest.mark.parametrize("placeholder", ["尚未回答。", "答：未作答", "答：", "还没收到答复。"])
def test_missing_qa_placeholders_have_no_quotation(placeholder):
    assert rank(FACT, title=FACT.query, body=placeholder, category="question") == Passage(
        0, 0, 0, "missing"
    )


@pytest.mark.parametrize(
    "claim",
    [
        "传感器需要联网。",
        "传感器不需要联网。",
        "传感器可以导出。",
        "传感器不允许导出。",
        "传感器限制为每次一百条。",
        "传感器每次最多五十条。",
    ],
)
def test_concrete_permissions_and_limits_outrank_proposals(claim):
    plan = Plan("传感器", "fact", (("传感器",),))
    proposal = "传感器操作提纲，计划评估每次一百条的限制。"
    hit, text = selected(plan, proposal + "\n" + claim)
    assert hit.kind == "result" and text == claim
    assert rank(replace(plan, intent="outline"), title="", body=proposal).score > (
        rank(replace(plan, intent="outline"), title="", body=claim).score
    )


@pytest.mark.parametrize(
    "claim",
    [
        "传感器能否联网",
        "传感器是否可以导出。",
        "传感器今后或将可以导出。",
        "传感器据称能够导出。",
        "传感器需要测试能否导出。",
        "传感器需要测试可以导出的假说。",
        "传感器每次一百条的说法没有确认。",
        "传感器计划每次导出一百条。",
        "传感器拟允许每次导出一百条。",
        "传感器的数量限制正在讨论。",
    ],
)
def test_uncertain_capabilities_and_limits_not_confirmed(claim):
    hit, _ = selected(Plan("传感器", "fact", (("传感器",),)), claim)
    assert hit.kind in ("plan", "discussion")


def test_do_not_move_another_clauses_measurement_to_the_requested_trend():
    plan = Plan("增加 7%", "fact", (("增加",),), ("7%",))
    unrelated = "注册量增加 3%，付费率下降 7%。"
    right = "注册量增加 7%，付费率下降 3%。"
    assert rank(plan, title="", body=unrelated).end == 0
    _, passage = selected(plan, unrelated + "\n" + right)
    assert passage == right


def test_credit_and_ordinal_share_the_last_line_but_only_the_number_is_ignored():
    def article(number, credit="水质公报", ending="。", claim=FINDING):
        title = f"材料试验转载{number}"
        text = f"# {title}\n{claim}\n转载自{credit}，刊次 {number}{ending}"
        hit, quote = selected(FACT, text, title=title)
        assert claim in quote
        assert hit.fold
        return hit

    copies = [article(n) for n in range(1, 6)]
    original = rank(FACT, title="材料试验", body=FINDING)
    assert not original.fold and original.score > max(hit.score for hit in copies)
    assert len({hit.fold for hit in copies}) == 1
    key = copies[0].fold
    assert article(2, credit="水质月报").fold != key
    assert article(2, ending="！").fold != key
    for changed in ["6.4%", "6.3‰", "负 6.3%"]:
        assert article(2, claim=FINDING.replace("6.3%", changed)).fold != key
    for credit in ("未知", "出处不详", "原作者待核实"):
        assert article(1, credit).fold != article(2, credit).fold
    for ending in ("。修订第 3 版。", "，复查不通过。", "。\n未获得确认。"):
        assert article(1, ending=ending).fold != article(2, ending=ending).fold


@pytest.mark.parametrize(
    "footer",
    [
        "内部发布，刊次 {n}。",
        "转载自公报，原文版本 {n}。",
        "转载自公报，刊次 {n}，结果存疑。",
        "原文已撤回，刊次 {n}。",
        "刊次 {n}。",
    ],
)
def test_unattributed_or_substantive_footer_never_collapses(footer):
    keys = []
    for number in (1, 2):
        title = f"抽检记录转载{number}"
        hit = rank(FACT, title=title, body=FINDING + "\n" + footer.format(n=number))
        keys.append(hit.fold)
    assert all(keys) and keys[0] != keys[1]


@pytest.mark.parametrize(
    "weak",
    [
        "备份一节写于 2023 年。",
        "备份文档字数 200 个。",
        "备份服务功能介绍，本文不讨论实测数据。",
        "备份没有成功的证据。",
    ],
)
def test_reference_to_a_test_is_not_a_test_outcome(weak):
    plan = Plan("备份", "fact", (("备份",),))
    hit = rank(plan, title="", body=weak)
    assert hit.kind == "discussion"
    concrete, text = selected(plan, weak + "\n备份没有成功。")
    assert concrete.kind == "result" and text == "备份没有成功。"


@pytest.mark.parametrize(
    ("plan", "before", "excerpt", "options"),
    [
        (
            Plan("检定", "fact", (("检定", "复核"),)),
            "",
            "问：复核合格吗？\r\n答：未通过。但只限首批。",
            {},
        ),
        (Plan("检定"), "## 检定\n", "实测未通过。", {}),
        (Plan("检定"), "第三章 检定\n", "实测未通过。", {}),
        (Plan("检定"), "| 检定 | 结果 |\n| --- | --- |\n", "| 现场 | 实测通过 |", {}),
        (Plan("检定"), "检定\t结果\n", "现场\t实测通过", {}),
        (Plan("检定"), "", "实测通过。", {"title": "检定", "category": "question"}),
        (Plan("检定"), "", "检定实测通过。", {"missing": "unlinked"}),
        (Plan("读数", "fact", (("读数",),), ("−9 GB",)), "", "读数实测 - 9 GB。", {}),
        (Plan("a b", groups=(("a b",),)), "", "A   B 实测通过。", {}),
        (Plan("v3.2"), "v3.2.1 已停用。\n", "V3.2 已通过。", {}),
        (Plan("单"), "", "单次实测已通过。", {}),
        (Plan("复验"), "", "复验已通过。", {"tags": ("复验",)}),
    ],
)
def test_long_documents_match_exhaustive_window_scan(monkeypatch, plan, before, excerpt, options):
    from app.services import retrieval_rank

    # Distant heading/table context, variable spacing, Unicode and a short
    # question can each affect which exact span, if any, may be returned.
    padding = "ß🍃前言。\n" * 320
    if before.startswith(("|", "检定\t")):
        padding = ("| 一 | 未知 |\n" if "|" in before else "一\t未知\n") * 250
    body = before + padding + excerpt + "\n" + "图例。" * 440
    fields = {"title": "现场资料", "body": body, **options}
    actual = rank(plan, **fields)
    monkeypatch.setattr(retrieval_rank, "_anchors", lambda *_: ())
    assert actual == rank(plan, **fields)
    if options.get("missing"):
        assert actual.end == 0
    else:
        assert excerpt in body[actual.start : actual.end]


def test_ascii_word_matching_keeps_its_existing_space_boundary():
    plan = Plan("a b", groups=(("a b",),))
    body = "前言。" * 500 + "A\u2009 B 实测通过。"
    assert rank(plan, title="", body=body) == Passage(0, 0, 0, "missing")


def test_sparse_windows_do_not_change_original_cuts_or_drop_later_qualifiers(monkeypatch):
    from app.services import retrieval_rank

    plan = Plan("检定", "fact", (("检定", "复验"),))
    bodies = []
    for width in (143, 144, 145, 319, 320, 321):
        intro = "检定待补。\n" + "前" * (1440 + width)
        claim = "复验实测未通过。仅限高温环境。但常温仍需确认。"
        bodies.append((intro + claim + "尾" * 1800, claim))
    hits = [rank(plan, title="检查记录", body=body) for body, _ in bodies]
    monkeypatch.setattr(retrieval_rank, "_anchors", lambda *_: ())
    for hit, (body, claim) in zip(hits, bodies, strict=True):
        assert hit == rank(plan, title="检查记录", body=body)
        assert claim in body[hit.start : hit.end]


def test_common_term_can_win_at_the_end_and_title_alone_stays_missing():
    body = "".join(f"第{i}轮占用{i}毫秒。" for i in range(500))
    claim = "末轮实测占用二十毫秒。"
    body += "\n" + claim
    hit, text = selected(Plan("占用"), body, title="汇编")
    assert hit.start == len(body) - len(claim) and text == claim
    assert rank(Plan("汇编"), title="汇编", body=body) == Passage(0, 0, 0, "missing")


@pytest.mark.parametrize(
    "status",
    [
        "结论暂缺",
        "测试结果：未测定",
        "尚未完成测定",
        "暂未得出明确结论",
        "未能形成定论",
        "尚无结论",
        "无结论",
        "结论暂无",
        "结论：—",
        "数据为空",
        "暂无可用数据",
        "实验编号 A-17",
        "第 15 次",
        "场次：三",
        "场次编号 180",
        "结果暂缺，但拟于周三复测",
        "结论暂缺，但后续复测第 3 次",
    ],
)
def test_absent_findings_and_identifiers_are_not_observations(status):
    note = f"防潮膜回潮率实测，{status}。"
    for category in ("report", "question"):
        hit, text = selected(FACT, note, category=category)
        assert hit.kind in {"discussion", "plan"} and text == note


@pytest.mark.parametrize(
    "observation",
    [
        "未检出异常",
        "通过检测",
        "合格",
        "不合格",
        "符合标准",
        "不达标",
        "结果没有达到目标",
        "结果没有改善",
        "未达到目标值",
        "未达预期",
        "未通过",
        "结论：无明显变化",
        "读数为 6.6%",
        "结论暂缺，但后续复测未通过",
        "尚无结论，但本次实测未达到目标",
    ],
)
def test_reported_outcome_survives_a_run_number_and_limit(observation):
    body = f"防潮膜回潮率第 18 次实测，{observation}。仅限低温。但不适用于室外。"
    hit, quote = selected(FACT, body)
    assert hit.kind == "result" and quote == body


@pytest.mark.parametrize("sep", ["。", "；", "。\n", "。\r\n", "\n"])
@pytest.mark.parametrize("status", ["结论暂缺。", "场次编号 35，结论未形成。", "尚未测定。"])
def test_adjacent_absence_stays_attached_to_its_caption(sep, status):
    note = f"防潮膜实测回潮率{sep}{status}"
    hit, text = selected(FACT, note)
    assert hit.kind != "result" and text == note
    for docs in ((note, FINDING), (FINDING, note)):
        actual, quote = selected(FACT, "\n\n".join(docs))
        assert actual.kind == "result" and FINDING in quote and status not in quote


@pytest.mark.parametrize("tab", [False, True])
@pytest.mark.parametrize("blank", ["暂缺", "未测定", "无明确结论", "—"])
def test_only_a_reading_not_a_table_counter_can_establish_a_result(tab, blank):
    def row(*cells):
        return "\t".join(cells) if tab else "| " + " | ".join(cells) + " |"

    header = row("材料", "场次编号", "回潮率(%)") + "\n"
    if not tab:
        header += row("---", "---", "---") + "\n"
    unavailable = row("防潮膜", "92", blank)
    reading = row("防潮膜", "21", "6.1")
    assert selected(FACT, header + unavailable)[0].kind != "result"
    for rows in ((unavailable, reading), (reading, unavailable)):
        body = header + "\n".join(rows)
        hit, quote = selected(FACT, body)
        assert hit.kind == "result" and quote.startswith(header) and quote.endswith(reading)


@pytest.mark.parametrize("reverse", [False, True])
def test_real_finding_and_outline_stay_above_repeated_incomplete_reports(reverse):
    reports = [f"防潮膜回潮率实测，场次 {i}，结论暂缺。" for i in range(1, 35)]
    finding = "防潮膜回潮率没有改善。仅在晴天采样。"
    docs = [*reports, PROPOSAL, finding]
    if reverse:
        docs.reverse()
    for plan, wanted in ((FACT, finding), (OUTLINE, PROPOSAL)):
        scores = {doc: rank(plan, title="", body=doc).score for doc in docs}
        assert scores.pop(wanted) > max(scores.values())
        hit, quote = selected(plan, "\n\n".join(docs))
        assert quote == wanted


@pytest.mark.parametrize("option", ["暂不支持", "支持"])
def test_capability_keyword_keeps_the_local_finding_with_its_qualification(option):
    from app.services.retrieval_intent import analyze

    plan = analyze("清柳 组队录像 支持")
    note = "清柳组队录像支持情况实测，场次编号 14，结论暂缺。"
    report = f"清柳的录音支持降噪，{option}组队录像。仅限桌面版。"
    good, quote = selected(plan, report)
    assert good.kind == "result" and quote == report
    assert good.score > rank(plan, title="", body=note).score
    for parts in ((note, report), (report, note)):
        _, text = selected(plan, "\n\n".join(parts))
        assert text == report
    if option == "暂不支持":
        assert not rank(analyze("清柳 支持组队录像"), title="", body=report).end


@pytest.mark.parametrize("question", [False, True])
def test_dense_incomplete_records_keep_the_same_late_result_with_pruning(monkeypatch, question):
    from app.services import retrieval_rank

    plan = Plan("压降", "fact", (("压降",),))
    early = "压降实测未达到目标。"
    records = "".join(f"压降第{i}次实测，结论暂缺。" for i in range(320))
    tail = "答：复测压降未达标。仅限室内。但不适用于低温。"
    body = early + records + "\n" + tail
    fields = dict(title="试运行", body=body, category="question" if question else "report")
    fast = rank(plan, **fields)
    monkeypatch.setattr(retrieval_rank, "_may_improve", lambda *_: True)
    assert fast == rank(plan, **fields)
    assert fast.kind == "result" and body[fast.start : fast.end] == tail


@pytest.mark.parametrize(
    "topic, statement",
    [
        ("春堰书屋", "逢周五闭馆"),
        ("春堰书屋", "星期六下午对外开放"),
        ("春堰书屋", "周日不开放"),
        ("春堰书屋", "今日休息"),
        ("春堰书屋", "开放时间为 08:30—17:45"),
        ("补证", "可在自助机办理"),
        ("补证", "不予办理"),
        ("补证", "须携带身份证原件"),
        ("补证", "凭回执领取"),
        ("会员卡", "可现场申办"),
        ("寄存", "最多保留七日"),
        ("寄存", "保留至周五"),
        ("寄存", "申请须在周五前提交"),
        ("寄存", "单有效期至月底"),
        ("寄存", "逾期作废"),
        ("环湖船", "单程需半小时"),
        ("环湖船", "票价每人十五元"),
        ("环湖船", "成人票 ￥25"),
        ("南线校车", "在河堤广场上车"),
        ("南线校车", "从石拱桥出发"),
        ("南线校车", "终点是梨园路口"),
        ("南线校车", "最后停靠望江码头"),
        ("服务台", "已关闭"),
        ("服务台", "仍在营业"),
        ("服务台", "暂停受理补办"),
        ("服务台", "提供免费包装"),
        ("随行壶", "净重四百克"),
        ("随行壶", "容积为 0.75 L"),
        ("随行壶", "有保温功能"),
    ],
)
def test_ordinary_assertions_outrank_questions_and_unconfirmed_text(topic, statement):
    q = Plan(topic, "fact", ((topic,),))
    claim = topic + statement
    actual = claim + "。"
    hit, excerpt = selected(q, actual)
    assert hit.kind == "result" and excerpt == actual
    for other in [claim + "吗？", "建议" + actual, claim + "，尚待证实。", "据传" + actual]:
        weak = rank(q, title="", body=other)
        assert weak.kind != "result" and weak.score < hit.score


@pytest.mark.parametrize("polarity", ["可", "不可", "不能"])
def test_short_capability_is_an_answer_in_either_direction(polarity):
    from app.services.retrieval_intent import analyze

    plan = analyze("储值卡可以转移余额吗？")
    claim = f"储值卡{polarity}转移余额"
    statement = claim + "。但仅限同一账户。"
    pending = claim + "，仍待确认。"
    for body in (pending + "\n" + statement, statement + "\n" + pending):
        hit, excerpt = selected(plan, body)
        assert hit.kind == "result" and excerpt == statement
    for weak in [claim + "吗。", "拟议：" + claim, claim + "，待证实。", claim + "的可行性分析。"]:
        assert rank(plan, title="", body=weak).kind != "result"


@pytest.mark.parametrize("old,new", [("可", "不可"), ("不可", "可")])
def test_corrected_short_capability_keeps_both_clauses(old, new):
    plan = Plan("储值卡转移余额", "fact", (("储值卡",), ("转移余额",)))
    previous = f"储值卡之前{old}转移余额。"
    body = previous + f"\r\n目前{new}转移余额。"
    hit, quote = selected(plan, body)
    assert hit.kind == "result" and quote == body
    unrelated = previous + f"\r\n目前{new}转移积分。"
    assert selected(plan, unrelated)[1] == previous


@pytest.mark.parametrize(
    "text",
    [
        "南线校车上车点。",
        "南线校车终点站：待定。",
        "南线校车终点是什么。",
        "南线校车在哪里上车？",
        "南线校车周三。",
        "南线校车开放时间。",
        "南线校车发车时间待通知。",
        "南线校车登记于 2026 年 3 月 4 日。",
        "南线校车 7 月 2 日 14 时 30 分归档。",
        "南线校车记录号 6521。",
        "南线校车方案拟收费 20 元。",
        "南线校车票价十五元仅供讨论。",
        "南线校车周一停运，未被证实。",
    ],
)
@pytest.mark.parametrize("category", ["report", "question"])
def test_topic_calendar_or_record_is_not_an_answer(text, category):
    q = Plan("南线校车", "fact", (("南线校车",),))
    assert rank(q, title="南线校车", body=text, category=category).kind != "result"


@pytest.mark.parametrize("sep", ["|", "\t"])
def test_service_schedule_needs_the_clock_in_its_own_column(sep):
    q = Plan("东区工坊", "fact", (("东区工坊",),))
    header = sep.join(["展区", "开放时间", "记录时间"]) + "\n"
    times = "10:00—16:00"
    log = header + sep.join(["东区工坊", "—", times])
    schedule = header + sep.join(["东区工坊", times, "—"])
    hit, quote = selected(q, schedule)
    assert hit.kind == "result" and quote == schedule
    assert selected(q, log)[0].kind == "discussion"


@pytest.mark.parametrize(
    "terms, other, answer",
    [
        ("水袋 容量", "水袋净重 6 千克。", "水袋容量 6 升。"),
        ("水袋 净重", "水袋容积 6 升。", "水袋净重 6 千克。"),
        ("夜航 耗时", "夜航票价 30 元。", "夜航耗时 30 分钟。"),
        ("夜航 票价", "夜航耗时 30 分钟。", "夜航票价 30 元。"),
        ("夜航 上车", "夜航终点是林亭。", "夜航在林亭上车。"),
        ("夜航 终点", "夜航在林亭上车。", "夜航终点是林亭。"),
        ("纪念馆 周三", "纪念馆周四闭馆。", "纪念馆周三照常开放。"),
        ("纪念馆 闭馆", "展览馆周一闭馆。", "纪念馆周三闭馆。"),
        ("年卡 转移余额", "储值卡可转移余额。", "年卡不可转移余额。"),
    ],
)
def test_title_cannot_transfer_a_different_unit_location_day_or_subject(terms, other, answer):
    q = Plan(terms, "fact", tuple((word,) for word in terms.split()))
    assert not rank(q, title=terms, body=other).end
    for body in [other + "\n" + answer, answer + "\n" + other]:
        hit, excerpt = selected(q, body, title=terms)
        assert hit.kind == "result" and excerpt == answer


@pytest.mark.parametrize(
    "terms, start, competing, continuation",
    [
        ("风塔 闭馆", "风塔周日开放，", "海馆周一闭馆。", "周一闭馆。"),
        ("高山号 终点", "高山号从城西发车，", "细雨号终点为云庄。", "终点为云庄。"),
        ("铜牌 转移余额", "铜牌可转赠积分，", "金牌不可转移余额。", "但不可转移余额。"),
    ],
)
def test_second_service_has_its_own_claim(terms, start, competing, continuation):
    q = Plan(terms, "fact", tuple((word,) for word in terms.split()))
    assert not rank(q, title="", body=start + competing).end
    hit, text = selected(q, start + continuation)
    assert hit.kind == "result" and text == start + continuation


@pytest.mark.parametrize(
    "instruction",
    [
        "先按年份分组，再按月份命名。",
        "第一步是拷贝原件。",
        "请在设置中选择备份。",
        "打开相册，选择原片并导出。",
    ],
)
def test_method_has_instructions_and_keeps_outline_search_distinct(instruction):
    method = Plan("相片归档怎么操作", "method", (("相片归档",),))
    actual = "相片归档：" + instruction
    outline = "相片归档步骤提纲，计划先创建目录再分类。"
    caption = "相片归档操作方法。"
    docs = [outline, caption, actual]
    for intent, wanted in (("method", actual), ("outline", outline)):
        plan = replace(method, intent=intent)
        _, text = selected(plan, "\n".join(docs))
        assert text == wanted
        assert max(docs, key=lambda doc: rank(plan, title="", body=doc).score) == wanted
    assert rank(method, title="", body=actual).kind == "result"
    assert rank(method, title="", body=caption).kind == "discussion"


def test_dense_daily_answers_keep_late_qualification_and_tie_break(monkeypatch):
    from app.services import retrieval_rank

    plan = Plan("延时服务", "fact", (("延时服务",),))
    first = "延时服务周五开放。" * 360
    last = "本月延时服务周日不开放。仅限这个月。"
    body = first + "\n" + last
    fast = rank(plan, title="", body=body)
    monkeypatch.setattr(retrieval_rank, "_may_improve", lambda *_: True)
    assert fast == rank(plan, title="", body=body)
    assert fast.kind == "result" and body[fast.start : fast.end] == last


@pytest.mark.parametrize(
    "topic,question,claim",
    [
        ("盘点", "谁来负责盘点", "盘点暂由库房主管负责。"),
        ("盘点", "盘点负责人是谁", "盘点负责人：仓储组。"),
        ("盘点", "盘点由谁处理", "盘点交给值班组处理。"),
        ("复核", "谁来负责复核", "结算组负责票据复核。"),
        ("差旅费", "差旅费由谁承担", "差旅费由派出单位承担。"),
        ("加急费", "谁垫付加急费", "加急费由申请人垫付。"),
        ("配送费", "配送费谁出", "配送费买家自理。"),
        ("退回", "为什么退回", "退回原因：缺少签章。"),
        ("延期", "为什么延期", "因场地维修，培训延期。"),
        ("延期", "为什么延期", "延期由于配件短缺。"),
        ("停机", "为何停机", "电压异常导致停机。"),
        ("撤单", "为何撤单", "撤单是因为重复下单。"),
        ("申报", "申报什么时候办", "申报每月十五日前提交。"),
        ("领款", "何时领款", "领款每周四下午集中办理。"),
        ("报送", "报送什么时候截止", "报送截止到本月底。"),
        ("访客", "访客允许做什么", "访客仅可查阅摘要。"),
        ("名册", "谁可以查阅名册", "名册只供考勤组查阅。"),
        ("访客", "访客可以编辑吗", "访客无权编辑档案。"),
        ("借调", "借调流程怎么做", "将借调申请交至人事部。"),
        ("调休", "调休怎么做", "在调休页面点击提交并填写事由。"),
    ],
)
def test_work_statement_has_a_relation_and_outweighs_unsettled_variants(topic, question, claim):
    intent = "method" if "怎么做" in question else "fact"
    plan = Plan(question, intent, ((topic,),))
    hit, quote = selected(plan, claim)
    assert hit.kind == "result" and quote == claim
    for weak in [question, "计划" + claim, claim[:-1] + "吗？", claim + "尚待确认。"]:
        assert rank(plan, title="", body=weak).kind != "result"
        assert rank(plan, title="", body=weak).score < hit.score
    outline = topic + "访谈提纲。"
    for docs in ((claim, outline), (outline, claim)):
        body = "\n\n".join(docs)
        assert selected(plan, body)[1] == claim
        assert selected(replace(plan, intent="outline"), body)[1] == outline


@pytest.mark.parametrize(
    "topic,text",
    [
        ("复核", "复核由哪一个部门负责。"),
        ("复核", "复核组负责的是哪几项。"),
        ("复核", "复核由业务组负责还是质检组。"),
        ("复核", "复核拟由业务组负责。"),
        ("复核", "复核由业务组负责，需进一步确认。"),
        ("复核", "复核由业务组负责，仍需进一步核实。"),
        ("复核", "复核由业务组负责，待核准。"),
        ("复核", "复核由业务组负责，正在征求意见。"),
        ("复核", "复核负责人：记录号 13。"),
        ("复核", "复核负责人：尚未指定。"),
        ("复核", "# 未确认分工\n业务组负责复核。"),
        ("复核", "复核谁来负责？\n行政组负责接待。"),
        ("运费", "运费由谁支付二十元。"),
        ("运费", "运费由客户承担的建议。"),
        ("运费", "运费由客户承担的方案。"),
        ("运费", "运费若由客户承担。"),
        ("运费", "运费由客户承担，审批中。"),
        ("退回", "是什么导致退回。"),
        ("退回", "退回原因：正在调查。"),
        ("退回", "退回原因：待核查。"),
        ("退回", "退回原因：尚未查证。"),
        ("退回", "退回原因：请填写原因。"),
        ("退回", "退回原因：尚无可靠信息。"),
        ("退回", "退回原因：未查明。"),
        ("退回", "退回原因：暂缺。"),
        ("退回", "退回原因：周一。"),
        ("补交", "补交日期记录：2026-04-02。"),
        ("补交", "补交截止时间：周几。"),
        ("补交", "补交截止时间：待核对。"),
        ("调休", "如何将调休表交给经理。"),
        ("调休", "在调休页面点击什么按钮。"),
        ("访客", "访客可以查看哪些文件。"),
        ("名册", "谁有权打印名册。"),
        ("名册", "谁能编辑名册。"),
        ("名册", "谁可以查看名册。"),
        ("访客", "访客可查看文件，待负责人批准。"),
        ("访客", "访客可编辑性讨论。"),
    ],
)
def test_work_question_pending_value_and_unrelated_answer_are_not_findings(topic, text):
    plan = Plan(topic, "fact", ((topic,),))
    assert rank(plan, title="", body=text).kind != "result"


def test_unexplained_reason_is_distinct_from_a_negative_observation():
    plan = Plan("质检", "fact", (("质检",),))
    missing = "质检延期原因：尚未查出。"
    finding = "质检复测未查出异常。"
    assert rank(plan, title="", body=missing).kind != "result"
    hit, quote = selected(plan, missing + "\n" + finding)
    assert hit.kind == "result" and quote == finding


@pytest.mark.parametrize(
    "other",
    [
        "仓储组负责盘点，行政组负责采购。",
        "采购由行政组负责，仓储组负责盘点。",
        "仓储组登记收货，行政组负责采购。",
        "仓储组负责盘点。\n行政组负责采购。",
        "# 仓储组\n行政组负责采购。",
        "仓储组可查看收货单，行政组可查看采购单。",
    ],
)
def test_department_and_duty_cannot_be_taken_from_different_clauses(other):
    plan = Plan("仓储组 采购", "fact", (("仓储组",), ("采购",)))
    claim = "仓储组负责采购，行政组负责盘点。仅限常用耗材。"
    assert rank(plan, title="仓储组", body=other).kind != "result"
    for docs in ((other, claim), (claim, other)):
        hit, quote = selected(plan, "\n\n".join(docs), title="仓储组")
        assert hit.kind == "result" and quote == claim


@pytest.mark.parametrize("intent", ["lookup", "fact"])
def test_dense_work_claims_keep_late_reply_and_qualifier_with_pruning(monkeypatch, intent):
    from app.services import retrieval_rank

    plan = Plan("快递费由谁承担", intent, (("快递费",),))
    repeated = "".join(f"快递费由寄件人支付，记录号 {i}。" for i in range(315))
    tail = "答：本次快递费由收件人承担。仅限普通件。"
    body = repeated + "\r\n" + tail
    fast = rank(plan, title="", body=body)
    monkeypatch.setattr(retrieval_rank, "_may_improve", lambda *_: True)
    assert fast == rank(plan, title="", body=body)
    assert fast.kind == "result" and body[fast.start : fast.end] == tail


@pytest.mark.parametrize("feature", ["双面打印", "批量导出", "离线查看"])
@pytest.mark.parametrize("marker", ["支持", "不支持", "暂未支持", "不再支持", "无法支持"])
def test_support_with_a_qualified_action_inherits_only_the_subject(feature, marker):
    from app.services.retrieval_intent import analyze

    plan = analyze(f"松帆 {feature} 支持")
    continuation = f"{marker}{feature}。"
    for first in ("支持扫描", "暂不支持扫描"):
        statement = f"松帆{first}，{continuation}"
        body = "# 松帆说明\r\n" + statement
        hit, quote = selected(plan, body, title="松帆说明")
        assert hit.kind == "result" and quote == body
        assert not rank(plan, title="松帆说明", body=f"松帆{first}，柳桥{continuation}").end
    assert selected(plan, continuation, title="松帆说明")[1] == continuation
    assert not rank(plan, title="松帆说明", body="柳桥" + continuation).end


def test_holding_a_credential_still_binds_the_action_to_its_subject():
    plan = Plan("取件处 打印", "fact", (("取件处",), ("打印",)))
    claim = "取件处持回执打印凭条。"
    hit, quote = selected(plan, claim)
    assert hit.kind == "result" and quote == claim
    assert not rank(plan, title="取件处", body="服务台持回执打印凭条。").end


def test_support_in_a_subject_does_not_skip_a_later_schedule_boundary():
    plan = Plan("展厅 开放", "fact", (("展厅",), ("开放",)))
    other = "支持无障碍的阅览室周五开放。"
    assert not rank(plan, title="展厅", body=other).end
