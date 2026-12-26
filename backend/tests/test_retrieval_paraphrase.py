import pytest

from app.services.retrieval_intent import analyze
from app.services.retrieval_paraphrase import disavowed, prepare


@pytest.mark.parametrize(
    ("question", "positive", "negatives"),
    [
        (
            "买个枫林团队版一年得花多少钱？",
            "枫林团队版套餐年费为88元。",
            ["枫林团队版月费为8元。", "枫林个人版年费88元。", "枫林团队版年费拟定88元。"],
        ),
        (
            "梧桐应用同步多久做一回？",
            "梧桐应用每隔10分钟同步一次。",
            ["梧桐应用同步一次需要10分钟。", "梧桐应用每隔10分钟上传一次。"],
        ),
        (
            "秋雨队拿到了创意奖吗？",
            "秋雨队获得创意奖。",
            ["秋雨队获得创意奖提名。", "秋雨队未获得创意奖。", "秋雨队获设计奖，远山队获创意奖。"],
        ),
    ],
)
def test_only_the_bound_claim_is_sufficient(question, positive, negatives):
    reading = prepare(analyze(question))
    assert reading and reading.plan.query == question
    assert reading.supports(positive)
    assert reading.supports("# 记录\n" + positive)
    assert not reading.supports("# 促销期间限定\n" + positive)
    assert not reading.supports(positive + "上述信息已撤销。")
    assert not any(reading.supports(other) for other in negatives)


@pytest.mark.parametrize(
    "question",
    [
        "枫林 v2.0 一年多少钱？",
        "《枫林》一年多少钱？",
        "枫林未同步多久执行一次？",
        "枫林同步多久上传一次？",
        "枫林一年多少钱，能否退款？",
        "枫林不拿了荣誉奖吗？",
    ],
)
def test_unbound_qualifiers_do_not_generate_a_retry(question):
    assert prepare(analyze(question)) is None


def test_initial_character_of_name_is_not_a_purchase_request():
    reading = prepare(analyze("开心助手每月多少钱？"))
    assert reading and not reading.supports("心助手月费8元。")


def test_disavowal_is_distinct_from_a_question_or_negative_result():
    assert disavowed("每隔3小时上传一次的说法不正确。")
    assert disavowed("涨价的消息并不属实。")
    assert not disavowed("涨价的消息不正确吗？")
    assert not disavowed("文件不能上传。")
