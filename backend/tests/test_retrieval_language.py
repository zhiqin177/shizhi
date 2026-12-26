"""Keyword facets, explicit constraints and the question mark have different meanings."""

import pytest
from library_support import call, upload

from app.services.retrieval_intent import analyze
from app.services.retrieval_match import matcher
from app.services.retrieval_rank import rank


@pytest.mark.parametrize("other", ["", "支持导出，", "暂不支持导出，"])
@pytest.mark.parametrize("marker", ["支持", "不支持", "暂未支持", "不再支持", "无法支持"])
def test_faceted_support_retrieves_both_answers_including_mixed_capabilities(user, other, marker):
    text = f"琥珀{other}{marker}分页打印。"
    doc = upload(user, "琥珀.md", "# 琥珀说明\n" + text)["entry"]
    question = "琥珀 分页打印 支持"
    answer = call(user, "library/retrieve", "POST", q=question)
    assert answer["status"] == "ok"
    (hit,) = answer["items"]
    assert hit["id"] == doc["id"] and text in hit["quote"]
    actual = call(user, f"library/{hit['id']}/versions/{hit['edition_id']}")["body"]
    assert actual[hit["start"] : hit["end"]] == hit["quote"]
    assert len(call(user, "library", q=question)["items"]) == 1


@pytest.mark.parametrize("q", ["琥珀 支持分页打印", "支持分页打印", "琥珀 支持 分页打印"])
def test_direct_affirmation_never_uses_different_capability(q):
    plan = analyze(q)
    text = "琥珀支持导出，暂不支持分页打印。"
    assert not rank(plan, title="琥珀", body=text).end


@pytest.mark.parametrize(
    "q", ["这个版本能领取优惠券吗？", "这款产品能领取优惠券吗？", "它能领取优惠券吗？"]
)
def test_modal_link_with_implicit_subject_is_not_a_required_word(q):
    plan = analyze(q)
    check = matcher(plan)
    assert plan.intent == "fact"
    for body in ("顾客可以领取优惠券。", "暂时无法领取优惠券。"):
        assert check(title="木舟门店版", body=body)
        assert rank(plan, title="木舟门店版", body=body).end
    assert not check(title="木舟门店版", body="此版本支持领取门票。")


@pytest.mark.parametrize("name", ["标准版", "旗舰版", "专业版"])
def test_question_does_not_drop_an_explicit_variant(name):
    plan = analyze(f"木舟{name}能领取优惠券吗？")
    check = matcher(plan)
    assert check(title=f"木舟{name}", body="暂时无法领取优惠券。")
    assert not check(title="木舟个人版", body="暂时无法领取优惠券。")


@pytest.mark.parametrize("name", ["性能", "节能", "智能", "可能", "职能", "功能", "储能", "光能"])
def test_question_does_not_split_an_ordinary_name(name):
    check = matcher(analyze(f"追光{name}指标是多少？"))
    assert not check(title="追光", body=f"追光{name[0]}指标是 80%。")


@pytest.mark.parametrize(
    "text",
    [
        "琥珀支持导出，云沫暂不支持分页打印。",
        "琥珀支持导出，平板端暂不支持分页打印。",
        "琥珀支持导出，云沫支持分页打印。",
        "云沫暂不支持分页打印，琥珀支持导出。",
        "琥珀支持导出，分页打印价格是三元。",
    ],
)
def test_an_open_capability_does_not_join_two_subjects_or_a_price(text):
    plan = analyze("琥珀 分页打印 支持")
    assert not rank(plan, title="打印指南", body=text).end


@pytest.mark.parametrize(
    "unit, prefixed",
    [
        ("米", "厘米"),
        ("米", "毫米"),
        ("米", "千米"),
        ("米", "公里"),
        ("升", "毫升"),
        ("克", "千克"),
        ("克", "毫克"),
        ("克", "微克"),
        ("秒", "毫秒"),
        ("秒", "微秒"),
        ("秒", "纳秒"),
        ("米", "平方米"),
        ("元", "万元"),
        ("瓦", "千瓦"),
        ("瓦", "瓦时"),
        ("升", "升/秒"),
        ("小时", "千瓦小时"),
    ],
)
def test_bare_units_preserve_scale_and_dimension(unit, prefixed):
    from app.services.retrieval_match import literal_match

    assert literal_match(unit, "实测4 " + unit + "。")
    assert not literal_match(unit, "实测4" + prefixed + "。")
    assert not literal_match("4" + unit, "实测4" + prefixed + "。")
    assert not literal_match("四" + unit, "实测四" + prefixed + "。")


@pytest.mark.parametrize(
    "measurement", ["4毫升", "4 克", "4 千克", "4升", "4米", "4厘米", "4 毫秒", "4千瓦时"]
)
def test_measurement_is_one_constraint_even_when_written_with_space(measurement):
    plan = analyze("枕石用量 " + measurement)
    assert plan.must == (measurement,)
    check = matcher(plan)
    unit = measurement[1:].strip()
    assert check(title="枕石用量", body="实际 4 " + unit + "。")
    assert not check(title="枕石用量 4", body="实际 9 " + unit + "。")


@pytest.mark.parametrize(
    "unit", ["千克", "千米", "千瓦时", "万元", "毫秒", "毫升", "公斤", "微克", "厘米"]
)
def test_scaled_units_attached_to_arabic_or_chinese_numerals(unit):
    from app.services.retrieval_match import literal_match

    for prefix in ("4", "四", "10 ", "十二"):
        text = "实测" + prefix + unit + "。"
        assert literal_match(unit, text)
        assert not literal_match(unit, text.replace(unit, unit + "/秒"))


@pytest.mark.parametrize("verb", ["升级", "升至", "升到", "升高", "升温"])
def test_a_numeric_release_or_trend_is_not_a_volume(verb):
    from app.services.retrieval_match import literal_match

    sentence = f"雾海 3.3 {verb}验证"
    assert analyze(sentence).must == ("3.3",)
    assert not literal_match("3.3 升", sentence)
    assert not literal_match("升", sentence)
