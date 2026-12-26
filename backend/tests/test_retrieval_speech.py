"""Request wording must not replace a subject, a condition or a measured value."""

import pytest

from app.services.retrieval_intent import analyze
from app.services.retrieval_speech import request_body


@pytest.mark.parametrize(
    "intro",
    ["我想问下", "麻烦帮我看看", "想了解一下", "我记不清了，", "请帮忙找下", "帮我核对一下"],
)
def test_spoken_requests_preserve_query_and_requirements(intro):
    question = "西桥园区不允许夜间通行吗？"
    actual = analyze(intro + question)
    expected = analyze(question)
    assert actual.query == intro + question
    assert actual.groups == expected.groups
    assert actual.intent == expected.intent


@pytest.mark.parametrize("term", ["下周", "下单", "下雨", "下载", "下个月", "下线", "下一次"])
def test_initial_xia_can_belong_to_an_event_or_date(term):
    assert request_body("我想问" + term + "怎么办") == term + "怎么办"


def test_protected_and_noninitial_words_are_not_request_preambles():
    title = "我想问下月报"
    assert title in analyze(f"请问《{title}》在哪里？").must
    assert request_body("研发组想了解一下设备") == "研发组想了解一下设备"


def test_measured_value_with_demonstrative_keeps_unit_model_and_relation():
    question = "北辰装置 TK-9 时延降到45 ms"
    actual = analyze("我想复核一下" + question + "这件事")
    assert actual.groups == analyze(question).groups
    assert actual.must == ("TK-9", "45 ms")
    assert actual.query.endswith("这件事")


@pytest.mark.parametrize("ending", ["21%", "21", "TK-9", "2倍"])
def test_demonstrative_does_not_disappear_after_unscoped_figures(ending):
    assert ("事",) in analyze("北辰报告" + ending + "那件事").groups
