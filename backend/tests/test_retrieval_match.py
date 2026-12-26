"""Both routes obey the same exact constraints, even in a long unrelated paragraph."""

import pytest

from app.services.retrieval_match import literal_match, matcher, prefixes
from app.services.retrieval_types import Plan


@pytest.mark.parametrize(
    "term,good,bad",
    [
        ("5 MW", "峰值5MW。", "峰值5 mW。"),
        ("5mW", "峰值5 mW。", "峰值5 MW。"),
        ("MW", "5MW", "5mW"),
        ("8 MB", "大小为8\u00a0MB", "大小为8 Mb"),
        ("8MB", "8 MB", "8 MBit/s"),
        ("-2 °C", "降至−2°C。", "降至2 °C。"),
        ("−2°C", "气温 -2 °C。", "气温 2°C。"),
        ("2°C", "气温2 °C。", "气温-2 °C。"),
        ("220", "首字延迟220ms。", "首字延迟1220ms。"),
        ("220", "220 毫秒", "220.5 毫秒"),
        ("12", "实测12%", "实测0.12%"),
        ("5 ms", "耗时5ms", "耗时15 ms"),
        ("v2.0", "软件V2.0已发布", "软件v2.01已发布"),
        ("2.0", "v2.0 发布", "v12.0"),
        ("v2.0", "v2.0。", "v2.0-rc1"),
        ("v2.0-rc1", "V2.0-RC1：证据", "v2.0-rc12"),
        ("3.1", "版本3.1", "3.1.5"),
        ("Qwen3", "推荐 qwen3。", "Qwen30"),
        ("Atlas", "测试 Atlas v2", "Atlas-Pro v2"),
        ("Atlas", "Atlas.md", "Next-Atlas"),
        ("Atlas-Pro", "Atlas-Pro v2", "Atlas-Pro-v2"),
        ("GPT-4", "gpt-4 模型", "GPT-4o 模型"),
        ("RAG", "实现rag。", "storage"),
        ("SQL", "SQL：整理", "NoSQL"),
        ("C++", "支持c++。", "支持C。"),
        ("R&D", "合并 r&d。", "R 和 D"),
        ("未通过", "核验未通过", "核验通过"),
        ("已通过", "核验已通过", "核验未通过"),
        ("%", "98%", "98"),
        ("_", "字段_序号", "字段序号"),
        ("[旧]", "回看[旧]", "旧"),
        ("中文", "中文目录", "中\n文"),
    ],
)
def test_specifics(term, good, bad):
    assert literal_match(term, good)
    assert not literal_match(term, bad)
    p = Plan("想核对" + term, must=(term,))
    check = matcher(p)
    assert check(title="", body=good)
    assert not check(title="", body=bad)
    assert not prefixes(p) or any(word.lower() in good.lower() for word in prefixes(p))


def test_local_semantic_path_does_not_require_overlap_with_the_question():
    plan = Plan(
        "舟厂减小能耗怎么做",
        "method",
        groups=(("减小能耗", "节能", "降低功耗"),),
        must=("舟厂",),
    )
    check = matcher(plan)
    assert check(title="舟厂技术", body="降低功耗，按档限频。") == "semantic"
    assert check(title="某厂技术", body="降低功耗，按档限频。") == ""
    assert check(title="舟厂", body="仅有讨论") == ""
    assert check(title="舟厂", body="", tags=("节能",)) == "semantic"
    assert check(title="舟", body="厂节能") == ""
    assert check(title="舟厂", body="降低", tags=("功耗",)) == ""


def test_lexical_route_and_concept_route_are_independent():
    assert matcher(Plan("城南 实验"))(title="城南", body="试验") == ""
    assert matcher(Plan("城南 实验"))(title="城南", body="实验") == "literal"
    plan = Plan("城南 实验", groups=(("实验", "试验"),), must=("城南",))
    check = matcher(plan)
    assert check(title="城南", body="实验") == "both"
    assert check(title="城南", body="试验") == "semantic"
    assert check(title="城北", body="实验") == ""


def test_must_not_disappear_on_fallback_or_be_assembled_from_different_numbers():
    for q in ("8 MB", "8MB"):
        plan = Plan(q, must=(q,))
        assert not matcher(plan)(title="8 Mb", body="共 12 MB")
        assert not matcher(plan)(title="8", body="MB")
        assert not matcher(plan)(title="8", body="Mb", tags=("MB",))
    plan = Plan("5 MW 设备", must=("5 MW",), groups=(("设备", "硬件"),))
    assert not matcher(plan)(title="5 mW 硬件", body="20 MW 设备")
    assert matcher(plan)(title="其他硬件", body="测得 5 MW") == "semantic"


def test_all_concept_groups_required_and_no_phrase_across_sections():
    p = Plan("怎么减少低温时耗电", "method", (("低温", "低温度"), ("耗电", "功耗", "电耗")))
    find = matcher(p)
    assert find(title="实验", body="低温功耗下降。")
    assert not find(title="实验", body="功耗下降。")
    assert not find(title="低温", body="电", tags=("耗",))
    assert not find(title="低温", body="电\n耗")
    assert not matcher(Plan(""))(title="甲", body="全文")


def test_no_false_positive_for_empty_or_adversarial_term():
    for term in ("", "  ", ".*", "(?s)", "?", ")", "[]", "\x00", "a" * 140):
        assert not literal_match(term, "字面匹配 only")
    assert not matcher(Plan("甲", groups=((),)))(title="甲", body="甲")


@pytest.mark.parametrize(
    "positive,negative",
    [
        ("支持下载", "不支持下载"),
        ("已支持离线", "并非已支持离线"),
        ("开放公测", "尚未开放公测"),
        ("允许导出", "不再允许导出"),
        ("通过验收", "尚未通过验收"),
        ("兼容", "并不 兼容"),
        ("可用", "不可用"),
        ("需要联网", "不需要联网"),
        ("支持", "没有正式支持"),
        ("不支持", "并非不支持"),
        ("可下载", "暂不可下载"),
    ],
)
def test_polarity_preserves_real_opposite_and_checks_all_occurrences(positive, negative):
    plan = Plan(positive, groups=((positive,),))
    check = matcher(plan)
    assert literal_match(negative, negative)
    assert not check(title="", body=f"桌面版{negative}。")
    assert check(title="", body=f"桌面版{negative}。手机端{positive}。")
    assert check(title="", body=f"旧版不通过，最新版{positive}。")


def test_open_question_accepts_unfavourable_evidence():
    p = Plan("能否支持下载？", "fact", (("下载", "download"),))
    assert matcher(p)(title="", body="本次不支持下载。") == "semantic"


def test_only_safe_positive_or_prefilter_may_run():
    for p, values in [
        (Plan("能耗是多少", groups=(("能耗", "用电量", "功耗"),)), ("能耗", "用电量", "功耗")),
        (Plan("性能", must=("v2.0",)), ("V2.0",)),
        (Plan("磁盘 占用", must=("−2 °C",)), ("-2°C", "−2 °C")),
        (Plan("检索", groups=(("RAG", "检索"),)), ("rag", "检索")),
    ]:
        for value in values:
            assert matcher(p)(title="", body=value)
            assert not prefixes(p) or any(x.lower() in value.lower() for x in prefixes(p))


@pytest.mark.parametrize(
    "term,good,bad",
    [
        ("5 MW", "峰值 5 MW，测试", "5 MW/h"),
        ("5 MW", "功率5MW。", "实测 5 MW·h"),
        ("5 MB", "体积5MB", "传输 5 MB/s"),
        ("5 MB", "大小 5 MB", "复制速率 5 MB／s"),
        ("5 MB", "大小5 MB", "复制 5 MB 每秒"),
        ("2 °C", "2°C", "− 2 °C"),
        ("3.0", "v3.0 目录", "3.0_RC1"),
        ("Atlas", "Atlas.md", "Atlas_Max v2"),
        ("LLM", "LLM 核心", "Mini_LLM"),
        ("Atlas", "Atlas.md", "Atlas/Pro"),
        ("C", "C语言", "C++ 代码"),
        ("支持下载", "支持下载", "尚未全面支持下载"),
        ("支持", "已支持", "不再对外支持"),
        ("支持", "已支持", "不能说支持"),
        ("支持", "已支持", "并非已支持"),
        ("支持", "已支持", "不一定支持"),
        ("5 MB", "- 容量 5 MB 可用", "差值为 - 5 MB"),
        ("2 °C", "- 温度 2 °C", "零下 2 °C"),
        ("−2 °C", "气温− 2 °C", "升到 2 °C"),
        ("5 MB/s", "5MB/s 下行", "5 Mb/s"),
        ("5 MW", "功率 5 MW", "功率 5 MW/时"),
        ("5 MW", "功率 5 MW", "功率 5 MW / h"),
        ("KB", "5 KB", "5 KB/s"),
        ("Alpha1", "Alpha1.md", "Alpha1_R4"),
        ("v1.0", "v1.0.txt", "v1.0_Beta"),
        ("12", "12 元", "1,012"),
        ("允许上传", "原定不允许，现允许上传", "还没完全允许上传"),
        ("支持", "不再否认。正式支持", "不再直接支持"),
        ("不支持", "当前不支持", "不是不支持"),
        ("支持", "目前支持", "未必支持"),
        ("2 °C", "温度 + 1 °C，另一温度 2°C", "- 2 °C"),
        ("C", "C 语言", "C# 代码"),
    ],
)
def test_preserves_measurement_model_and_stance(term, good, bad):
    check = matcher(Plan(term, must=(term,)))
    assert check(title="", body=good)
    assert not check(title="", body=bad)
    assert check(title="", body=f"{bad}。{good}")
    assert literal_match(term, good)
    assert not literal_match(term, bad)


@pytest.mark.parametrize(
    "terms,bad,good",
    [
        (("下降", "25%"), "时延上升25%，费用下降3%。", "时延下降25%，费用上升3%。"),
        (("上升", "3%"), "时延上升25%，费用下降3%。", "时延上升3%，费用下降25%。"),
        (("下降", "25%"), "费用下降3%，时延上升25%。", "费用上升3%，时延下降25%。"),
        (("支持导出", "PDF"), "不支持导出 PDF，只支持导出 TXT。", "支持导出 PDF，不支持导出 TXT。"),
        (("支持导出", "PDF"), "支持导出 TXT 但不支持导出 PDF。", "支持导出 PDF，但不支持导出 TXT。"),
        (("支持导出", "PDF"), "不支持导出 PDF 只支持导出 TXT。", "支持导出 PDF，不支持导出 TXT。"),
        (("不支持导出", "PDF"), "支持导出 PDF，不支持导出 TXT。", "不支持导出 PDF，支持导出 TXT。"),
        (("v3.0", "支持上传"), "v3.0不支持上传，v3.1支持上传。", "v3.1不支持上传，v3.0支持上传。"),
        (("支持上传",), "曾经支持上传，现已不支持上传。", "之前不支持上传，现已支持上传。"),
        (("支持上传",), "以前支持上传，但现在已不支持上传。", "现在已支持上传，早先不支持上传。"),
        (("A型", "5 mW"), "A型 5 MW，B型 5 mW。", "A型 5 mW，B型 5 MW。"),
        (("时延", "80ms"), "时延 60 ms，缓存失效需 80ms。", "时延 80ms，缓存失效需 60ms。"),
    ],
)
def test_do_not_mix_competing_assertions_within_one_sentence(terms, bad, good):
    from app.services.retrieval_match import local_evidence
    from app.services.retrieval_rank import rank

    groups = tuple((term,) for term in terms)
    p = Plan(" ".join(terms), "fact", groups)
    assert not local_evidence(groups, bad)
    assert local_evidence(groups, good)
    assert not rank(p, title="", body=bad).end
    for text in (good, good + bad, bad + good):
        passage = rank(p, title="", body=text)
        assert text[passage.start : passage.end] == good


def test_an_open_question_reports_both_directions_and_keeps_conditions():
    from app.services.retrieval_match import local_evidence

    assert local_evidence((("导出",),), "支持导出 PDF，不支持导出 TXT。")
    assert local_evidence((("回潮率",), ("6.3%",)), "实测回潮率，低温下为 6.3%。")
    assert local_evidence((("费用",), ("1,000 元",)), "费用为 1,000 元，年付。")
    assert local_evidence((("下载",), ("支持下载",)), "实际支持下载，但只在本机。")
    assert literal_match("必须联网", "新版本必须联网")
    assert not literal_match("必须联网", "不是必须联网")


@pytest.mark.parametrize(
    "term,good,bad",
    [
        ("一小时", "约一小时", "十一小时"),
        ("一个小时", "限一个小时", "用时二十一个小时"),
        ("三个月", "三个月到期", "十三个月到期"),
        ("二个月", "已满二个月", "已满十二个月"),
        ("三十人", "共有三十人", "到场一百三十人"),
        ("七天", "七天可退", "十七天内"),
        ("五千瓦时", "每月五千瓦时", "每月二十五千瓦时"),
        ("一小时", "一小时可用", "零点一小时可用"),
        ("3 个月", "合同期3个月", "另有13个月"),
        ("2个工作日", "2 个工作日内答复", "12 个工作日"),
        ("30 个人", "限30个人", "共130个人"),
        ("续费成功", "刚刚续费成功", "未续费成功"),
        ("续费", "按时续费", "尚未续费"),
        ("续订", "按时续订", "没有续订"),
        ("续期", "已经续期", "本月未续期"),
        ("已续订", "本月已续订", "并非已续订"),
        ("已续费", "已续费", "不是已续费"),
        ("未续费", "确实未续费", "并非未续费"),
        ("已发布", "已发布", "暂未正式发布"),
    ],
)
def test_relative_duration_and_payment_actions(term, good, bad):
    assert literal_match(term, good)
    assert not literal_match(term, bad)
    check = matcher(Plan(term, groups=((term,),)))
    assert check(title="", body=good)
    assert not check(title="", body=bad)
    assert not prefixes(Plan(term, must=(term,))) or any(
        part in good for part in prefixes(Plan(term, must=(term,)))
    )
