"""Matching words and a surviving copy are different from the requested evidence."""

import pytest
from library_support import call, upload


def ask(user, q, **options):
    return call(user, "library/retrieve", "POST", q=q, **options)


@pytest.mark.parametrize("key", ["提纲", "大纲", "框架"])
def test_report_does_not_answer_a_request_for_its_outline(user, key):
    upload(user, "实地记录.md", "# 水岸供电研究\n水岸供电实测电压为 24 V。")
    page = ask(user, f"水岸 供电 {key}" if key != "框架" else "水岸 供电 报告框架")
    assert page["status"] in ("no_evidence", "empty")
    assert not any(it["kind"] == "plan" for it in page["items"])
    doc = upload(user, "写作规划.md", "# 水岸供电提纲\n水岸供电研究提纲列出场景、访谈和结论三节。")[
        "entry"
    ]
    full = ask(user, f"水岸 供电 {key}" if key != "框架" else "水岸 供电 报告框架")
    assert full["status"] == "ok" and full["items"][0]["id"] == doc["id"]


@pytest.mark.parametrize("q", ["青星 续航 电池", "青星 电池 续航实测"])
def test_no_answer_from_a_planned_measurement(user, q):
    upload(user, "计划.md", "# 青星电池续航提纲\n青星电池续航实测计划，下周拟测试。")
    result = ask(user, q)
    assert result["status"] != "ok"
    assert not any(item["kind"] == "result" for item in result["items"])


def put(user, n, speaker, value, *, repost=False):
    label = "转载" + str(n) if repost else ""
    credit = f"\n转载自实验室{speaker}，刊次 {n}。" if repost else ""
    return upload(
        user,
        f"文库{n}.md",
        f"# 青铜泵噪声评估{label}\n青铜泵噪声实测，实验室{speaker}测得噪声为 {value} 分贝。{credit}",
    )["entry"]


def test_count_distinct_primary_observations_before_paging(user):
    many = "青铜泵两家实验室噪声各是多少？"
    single = "青铜泵 噪声 实测"
    for i in range(3):
        put(user, i, "甲", 14, repost=True)
    for q in (single, many):
        page = ask(user, q, limit=1)
        assert page["status"] == "no_evidence" and page["items"]
        assert "14 分贝" in page["items"][0]["quote"]
        assert len(page["items"][0]["folded_ids"]) == 2
    one = put(user, 4, "甲", 14)
    assert ask(user, single)["status"] == "ok"
    assert ask(user, many)["status"] == "no_evidence"
    put(user, 5, "甲", 16)
    assert ask(user, many)["status"] == "no_evidence"
    two = put(user, 6, "乙", 24)
    page = ask(user, many, limit=1)
    assert page["status"] == "ok" and page["total"] == 4
    front = ask(user, many, limit=2)
    assert two["id"] in {hit["id"] for hit in front["items"]}
    assert ask(user, many, entry_id=one["id"], version=one["version"])["status"] == "no_evidence"
    assert call(user, "library", q=many)["total"] == 6


_MANY = "琥珀扇两家实验室噪声各是多少？"
_MEASURE = "琥珀扇 噪声 实测"


def report(user, index, text, title="琥珀扇噪声记录"):
    return upload(user, f"记录{index}.md", f"# {title}\n{text}")["entry"]


@pytest.mark.parametrize(
    "scope",
    [
        "双方",
        "甲乙两家",
        "甲方和乙方",
        "两个机构",
        "甲乙实验室",
        "多家实验室",
        "实验室甲、实验室乙",
        "甲实验室与乙实验室",
    ],
)
def test_measurement_needs_two_independently_attributed_records(user, scope):
    q = f"琥珀扇 {scope} 噪声 实测"

    def add(i, speaker):
        return report(user, i, f"琥珀扇{scope}噪声实测，{speaker}测得噪声为 {i + 20} 分贝。")

    one = add(1, "实验室甲")
    add(2, "甲实验室")
    page = ask(user, q)
    assert page["total"] == 2 and page["status"] == "no_evidence"
    two = add(3, "乙实验室")
    add(4, "实验室甲")
    first = ask(user, q, limit=1)
    rest = ask(user, q, offset=1, limit=3)
    ids = [h["id"] for h in first["items"] + rest["items"]]
    assert first["status"] == rest["status"] == "ok"
    assert len(set(ids)) == 4 and two["id"] in ids[:2]
    assert [row["id"] for row in call(user, "library", q=q)["items"]] == ids
    assert ask(user, q, entry_id=one["id"], version=one["version"])["status"] == "no_evidence"


@pytest.mark.parametrize(
    "a,b",
    [
        ("甲实验室", "实验室乙"),
        ("实验室甲", "乙实验室"),
        ("兰湾实验室", "林丘实验室"),
    ],
)
def test_measurement_byline_in_title_is_not_required_to_repeat_in_quote(user, a, b):
    for i, speaker in enumerate([a, b]):
        report(
            user, i, "采样记录。\n琥珀扇噪声实测为 " + str(26 + i) + " 分贝。", speaker + "｜琥珀扇噪声"
        )
    page = ask(user, _MANY)
    assert page["status"] == "ok" and page["total"] == 2


@pytest.mark.parametrize(
    "speaker",
    [
        "甲方实验室",
        "由甲实验室",
        "本次实验室",
        "我方实验室",
        "实验室甲方",
        "实验室乙转述实验室甲",
        "实验室乙转载实验室甲",
        "实验室甲与实验室乙共同",
        "该实验室",
        "另一家实验室",
    ],
)
def test_one_witness_cannot_be_recounted_or_invented(user, speaker):
    for i, name in enumerate(["实验室甲", speaker]):
        report(user, i, f"琥珀扇噪声实测，{name}测得噪声为 {32 + i} 分贝。")
    page = ask(user, _MANY)
    assert page["status"] == "no_evidence" and page["total"] == 2
    assert call(user, "library", q=_MANY)["total"] == 2


@pytest.mark.parametrize("credit", ["松林实验室 甲", "实验室甲称实验室乙", "实验室甲、实验室乙共同"])
def test_one_record_cannot_supply_two_independent_originals(user, credit):
    report(user, 1, f"琥珀扇噪声实测，{credit}测得噪声为 29 分贝。")
    assert ask(user, _MANY)["status"] == "no_evidence"


@pytest.mark.parametrize(
    "note",
    [
        "转发功能已开启。",
        "转发按钮可用。",
        "转发速率另测。",
        "未经授权不得转载。",
        "禁止转载",
        "转发 功能正常。",
        "转发测试完成。",
        "转发功能由林森实验室开启。",
        "实测时转发了十条消息。",
        "小组支持消息转发。",
    ],
)
def test_forwarding_feature_does_not_remove_primary_reading(user, note):
    report(user, 1, "琥珀扇噪声实测，实验室甲测得 23 分贝。\n" + note)
    assert ask(user, _MEASURE)["status"] == "ok"
    report(user, 2, "琥珀扇噪声实测，实验室乙测得 26 分贝。")
    assert ask(user, _MANY)["status"] == "ok"


@pytest.mark.parametrize(
    "note",
    [
        "本文为转载。",
        "本文由实验室乙转发分享。",
        "转载稿",
        "本稿摘编自实验室甲。",
        "此文为转发件。",
        "本文据实验室原文改写。",
        "转发自林谷实验室。",
        "本文仅转述实验室甲的结果。",
    ],
)
def test_secondary_text_is_visible_without_becoming_evidence(user, note):
    report(user, 1, "琥珀扇噪声实测，实验室甲测得 23 分贝。\n" + note)
    page = ask(user, _MEASURE)
    assert page["status"] == "no_evidence" and "23 分贝" in page["items"][0]["quote"]
    assert call(user, "library", q=_MEASURE)["total"] == 1


@pytest.mark.parametrize(
    "line",
    [
        "实测只讨论测试方法。",
        "实测仅是一次讨论，未产出数据。",
        "未曾实测，只是讨论。",
        "只提供讨论，没有实际结果。",
        "实测讨论，暂无结果。",
    ],
)
def test_planning_or_discussion_is_not_a_measurement(user, line):
    report(user, 1, "琥珀扇噪声" + line, "琥珀扇噪声实测")
    page = ask(user, _MEASURE)
    assert page["status"] == "no_evidence" and page["total"] == 1


@pytest.mark.parametrize(
    "line",
    [
        "计划下周讨论提纲。",
        "提纲尚未制定。",
        "只讨论提纲写法。",
        "原报告中引用了提纲。",
        "计划研究市场。",
        "只讨论研究范围、研究方法。",
        "讨论是否下周提交？",
        "为何需要大纲？",
        "拟测量风速、噪声。",
        "原报告包括实验和测量。",
        "实测噪声为 34 分贝。",
    ],
)
def test_outline_must_have_its_own_content(user, line):
    q = "琥珀扇 噪声 提纲"
    report(user, 1, "琥珀扇噪声" + line, "琥珀扇噪声提纲")
    page = ask(user, q)
    assert page["status"] == "no_evidence" and page["total"] == 1
    assert call(user, "library", q=q)["total"] == 1


@pytest.mark.parametrize(
    "text",
    [
        "提纲：一、环境 二、设备。",
        "提纲包含环境、设备与对照。",
        "访谈提纲：何时感觉吵？",
        "访谈提纲：先问使用频率，再问感受。",
        "访谈提纲：为什么尚未离开？",
        "讨论提纲：一、现状 二、应对。",
    ],
)
def test_substantive_outline_precedes_mentions_before_paging(user, text):
    q = "琥珀扇 噪声 提纲"
    row = report(user, 1, "琥珀扇噪声" + text)
    report(user, 2, "琥珀扇噪声提纲只讨论写法。", "琥珀扇噪声提纲")
    page = ask(user, q, limit=1)
    assert page["status"] == "ok" and page["total"] == 2
    assert page["items"][0]["id"] == row["id"]
    assert call(user, "library", q=q)["items"][0]["id"] == row["id"]


@pytest.mark.parametrize(
    "credit", ["由兰庭实验室", "本次由兰庭实验室", "据兰庭实验室", "林丘实验室转发兰庭实验室"]
)
def test_reporting_verbs_are_not_part_of_a_laboratory_name(user, credit):
    for i, who in enumerate(["兰庭实验室", credit]):
        report(user, i, f"琥珀扇噪声实测，{who}测得噪声为 {i + 30} 分贝。")
    assert ask(user, _MANY)["status"] == "no_evidence"


@pytest.mark.parametrize("role", ["方", ""])
def test_two_explicit_speakers_not_just_the_topic_or_entry_count(user, role):
    q = "琥珀扇 甲乙双方 噪声 实测"
    for i, who in enumerate("甲丙乙"):
        report(user, i, f"琥珀扇甲乙双方噪声实测，{who}{role}测得噪声为 {i + 30} 分贝。")
        page = ask(user, q)
        assert page["status"] == ("ok" if who == "乙" else "no_evidence")


def test_record_mentions_discussion_before_a_real_observation(user):
    report(user, 1, "琥珀扇噪声只讨论过价格，后续实测为 21 分贝。", "琥珀扇噪声实测")
    page = ask(user, _MEASURE)
    assert page["status"] == "ok" and "21 分贝" in page["items"][0]["quote"]


def test_explicit_three_laboratories_require_three_originals(user):
    q = "琥珀扇 三家实验室 噪声 实测"
    for i, who in enumerate("甲乙甲丙"):
        report(user, i, f"琥珀扇三家实验室噪声实测，实验室{who}测得噪声为 {i + 31} 分贝。")
        page = ask(user, q, limit=1)
        assert page["status"] == ("ok" if who == "丙" else "no_evidence")


@pytest.mark.parametrize("value", ["35 分贝", "31.5 分贝", "22 ℃", "5 月 16 日"])
def test_number_after_a_generic_lab_is_not_a_second_witness(user, value):
    report(user, 1, "琥珀扇噪声实测，实验室甲测得 23 分贝。")
    report(user, 2, "琥珀扇噪声实测，实验室 " + value + "。")
    assert ask(user, _MANY)["status"] == "no_evidence"


@pytest.mark.parametrize(
    ("text", "status"),
    [
        ("一、调查对象\n二、频率", "ok"),
        ("是否有噪声？", "ok"),
        ("提出要求，下周起草。", "no_evidence"),
        ("讨论提纲是否发布？", "no_evidence"),
        ("仅讨论样本、设备。", "no_evidence"),
        ("# 另一份报告\n一、访问记录", "no_evidence"),
    ],
)
def test_adjacent_outline_item_must_belong_to_the_heading(user, text, status):
    row = report(user, 1, "琥珀扇噪声访谈提纲\n" + text, "琥珀扇研究")
    result = ask(user, "琥珀扇 噪声 提纲")
    assert result["status"] == status
    hit = result["items"][0]
    body = call(user, f"library/{row['id']}/versions/{hit['edition_id']}")["body"]
    assert body[hit["start"] : hit["end"]] == hit["quote"] and "提纲" in hit["quote"]


@pytest.mark.parametrize(
    "title", ["媒体转载｜琥珀扇噪声", "琥珀扇噪声（转载）", "原文转发｜琥珀扇噪声"]
)
def test_copy_credit_in_headline_is_not_a_second_source(user, title):
    report(user, 1, "琥珀扇噪声实测，实验室甲测得 23 分贝。")
    report(user, 2, "琥珀扇噪声实测，实验室乙测得 26 分贝。", title)
    assert ask(user, _MANY)["status"] == "no_evidence"


@pytest.mark.parametrize("scope", ["测量结果", "复测", "测量", "实验室甲与实验室乙", "双方的结果"])
def test_rewording_the_measurement_never_upgrades_a_reprint(user, scope):
    q = f"琥珀扇 噪声 {scope}"
    report(user, 1, f"琥珀扇噪声{scope}，实验室甲测得噪声为 35 分贝。\n转载自实验室甲。")
    page = ask(user, q)
    assert page["status"] == "no_evidence" and page["total"] == 1


@pytest.mark.parametrize("scope", ["两家实验室", "双方"])
@pytest.mark.parametrize(
    "second",
    [
        "实验室乙实测高原仪噪声为 38 分贝。",
        "实验室乙实测湖湾仪功率为 38 W。",
        "实验室乙转载：湖湾仪噪声实测 20 分贝。",
        "实验室乙转发：湖湾仪噪声实测 20 分贝。",
    ],
    ids=["other-product", "other-metric", "reprint", "forward"],
)
def test_requires_actual_second_observation(user, scope, second):
    first = "实验室甲实测湖湾仪噪声为 20 分贝。"
    for i, text in enumerate((first, second)):
        report(user, i, text, "湖湾仪噪声")
    q = f"湖湾仪 {scope} 噪声 实测"
    page = ask(user, q)
    assert page["status"] == "no_evidence"
    assert first in page["items"][0]["quote"]
    assert call(user, "library", q=q)["total"] == 2
    original = report(user, 2, "实验室乙实测湖湾仪噪声为 27 分贝。", "湖湾仪噪声")
    assert ask(user, q, limit=1)["status"] == "ok"
    hits = ask(user, q, limit=2)["items"]
    assert original["id"] in {hit["id"] for hit in hits}
    assert all(second not in hit["quote"] for hit in hits)


@pytest.mark.parametrize(
    "text",
    [
        "实验室乙实测 38 分贝。",
        "实验室乙测得噪声为 38 分贝。",
        "乙实验室实测，平均噪声为 38 分贝。",
        "实验室乙：实测值为 38 分贝。",
        "实验室乙实测，读数为 38 分贝。",
        "北山实验室独立实测结果为 38 分贝。",
        "实验室乙实测，湖湾仪的噪声为 38 分贝。",
        "实验室乙实测噪声为 38 分贝。转发功能已开启。",
    ],
)
def test_heading_can_supply_an_omitted_topic_for_a_reading(user, text):
    report(user, 0, "实验室甲实测湖湾仪噪声为 20 分贝。", "湖湾仪噪声")
    row = report(user, 1, text, "湖湾仪噪声")
    page = ask(user, "湖湾仪 双方 噪声 实测")
    assert page["status"] == "ok"
    hit = next(h for h in page["items"] if h["id"] == row["id"])
    body = call(user, f"library/{row['id']}/versions/{hit['edition_id']}")["body"]
    assert "38 分贝" in hit["quote"] == body[hit["start"] : hit["end"]]


@pytest.mark.parametrize(
    "text",
    [
        "乙实验室实测冰泉罐压强为 37 千帕。",
        "实验室乙：冰泉罐温度实测为 37 ℃。",
        "乙实验室实测，压力为 37 千帕。",
        "实验室乙测得功率为 37 W。",
        "乙实验室对岩谷罐实测，温度为 37 ℃。",
        "实验室乙的测量对象是岩谷罐，温度实测为 37 ℃。",
        "实验室乙实测温度为 37 ℃，测量对象为岩谷罐。",
        "松溪罐功率实测为 38 W，实验室乙实测岩谷罐温度为 37 ℃。",
        "实验室乙转载｜松溪罐温度实测为 37 ℃。",
        "乙实验室转发了松溪罐温度实测原文：37 ℃。",
        "实验室乙转载了松溪罐温度实测结果 37 ℃。",
        "实验室乙转载《松溪罐》温度实测为 37 ℃。",
        "本文系二次转发。实验室乙实测松溪罐温度为 37 ℃。",
    ],
)
def test_different_reading_cannot_borrow_its_subject_from_a_shared_heading(user, text):
    report(user, 0, "实验室甲实测松溪罐温度为 19 ℃。", "松溪罐温度")
    report(user, 1, text, "松溪罐温度")
    assert ask(user, "松溪罐 双方 温度 实测")["status"] == "no_evidence"


def test_same_heading_does_not_override_a_byline_in_the_observation(user):
    report(user, 0, "实验室甲实测松溪罐温度为 19 ℃。", "松溪罐温度")
    report(user, 1, "实验室甲实测松溪罐温度为 21 ℃。", "实验室乙｜松溪罐温度")
    assert ask(user, "松溪罐 双方 温度 实测")["status"] == "no_evidence"


@pytest.mark.parametrize(
    "content",
    [
        "实验室乙实测高原仪噪声为 38 分贝，峰值为 45 分贝。",
        "实验室乙实测高原仪噪声为三十八分贝。",
        "乙实验室实测 38 分贝，测试的是高原仪。",
        "实验室乙实测湖湾仪功率 5 W、高原仪噪声 38 分贝。",
        "实验室乙实测 38 W。",
        "实验室乙实测高原仪噪声比湖湾仪高 28 分贝。",
    ],
)
def test_another_subject_or_quantity_is_not_a_second_reading(user, content):
    report(user, 0, "实验室甲实测湖湾仪噪声为 20 分贝。", "湖湾仪噪声")
    report(user, 1, content, "湖湾仪噪声")
    assert ask(user, "湖湾仪 双方 噪声 实测")["status"] == "no_evidence"


@pytest.mark.parametrize(
    ("title", "content"),
    [
        ("湖湾仪噪声", "实验室乙实测结果：室温环境下，噪声为 38 分贝。"),
        ("湖湾仪噪声", "实验室乙实测平均 38.5 分贝，峰值为 42 分贝。"),
        ("湖湾仪噪声", "实验室乙实测湖湾仪噪声为三十八分贝。"),
        ("实验室乙｜湖湾仪噪声", "实测值为 38 分贝。"),
        ("实验室乙｜湖湾仪噪声", "实测 38 dB。"),
        ("高原仪噪声", "实验室乙实测湖湾仪噪声为 38 分贝。"),
    ],
)
def test_current_reading_or_abbreviated_value_still_counts(user, title, content):
    report(user, 0, "实验室甲实测湖湾仪噪声为 20 分贝。", "湖湾仪噪声")
    report(user, 1, content, title)
    assert ask(user, "湖湾仪 双方 噪声 实测")["status"] == "ok"


def test_short_reading_with_explicit_unit_and_org(user):
    report(user, 0, "实验室甲实测湖湾仪噪声为 20 dB。", "湖湾仪噪声")
    report(user, 1, "实验室乙：38 dB。", "湖湾仪噪声实测")
    assert ask(user, "湖湾仪两家实验室噪声各是多少？")["status"] == "ok"


@pytest.mark.parametrize(
    "phrase",
    [
        "测量对象为{device}，噪声实测为 38 分贝。",
        "测量对象为{device}噪声，实测为 38 分贝。",
        "实测的是{device}噪声，读数为三十八分贝。",
        "实测对象为{device}，实测指标为噪声，值为 38 分贝。",
        "实测噪声为 38 分贝。测试对象为{device}。",
    ],
)
def test_explicit_subject_field_matches_the_reading(user, phrase):
    report(user, 0, "实验室甲实测湖湾仪噪声为 20 分贝。", "湖湾仪噪声")
    q = "湖湾仪 双方 噪声 实测"
    for i, device in enumerate(("高原仪", "湖湾仪"), start=1):
        report(user, i, "实验室乙：" + phrase.format(device=device), "湖湾仪噪声")
        assert ask(user, q)["status"] == ("ok" if i == 2 else "no_evidence")


@pytest.mark.parametrize(
    ("text", "status"),
    [
        ("实验室乙转载湖湾仪噪声实测结果为 20 分贝。", "no_evidence"),
        ("实验室乙转发湖湾仪噪声实测记录 20 分贝。", "no_evidence"),
        ("乙实验室转发的湖湾仪噪声实测为 20 分贝。", "no_evidence"),
        ("实验室乙转发了两条消息，湖湾仪噪声实测为 38 分贝。", "ok"),
        ("实验室乙转发功能由另一机构设计，湖湾仪噪声实测为 38 分贝。", "ok"),
        ("实验室乙实测湖湾仪噪声为 38 分贝，切勿转载。", "ok"),
    ],
)
def test_credit_is_distinct_from_forwarding_as_a_feature_or_a_prohibition(user, text, status):
    report(user, 0, "实验室甲实测湖湾仪噪声为 20 分贝。", "湖湾仪噪声")
    report(user, 1, text, "湖湾仪噪声")
    assert ask(user, "湖湾仪 双方 噪声 实测")["status"] == status
