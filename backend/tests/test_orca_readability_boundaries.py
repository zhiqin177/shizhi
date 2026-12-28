"""Additional boundaries for the coordination filter, beyond the baseline suite."""

from test_reading_feed import detail, page
from test_research_readability import ANSWER, QUESTION, add_stored

from app.services.research import question_only


def test_verification_handoff_is_not_research():
    text = "需要继续验证哪台演示设备？"
    assert not question_only(text)
    assert not question_only(text, context=True)


def test_comparison_after_a_clarification_is_research():
    text = "你说的是哪个版本，和上个版本有何区别？"
    assert question_only(text) == text


def test_long_conclusion_is_not_removed_by_a_short_intro(user):
    body = "正在为你核对。\n" + "已完成对照。" * 95 + "\n结论：" + ANSWER
    (key,) = add_stored(user, [(QUESTION, body)])
    (visible,) = page(user)["items"]
    assert visible["id"] == key and detail(user, visible["key"])["body"] == body
