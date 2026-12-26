"""Limit status questions to confirmed facts in a synthetic project inventory."""

import pytest
import test_portfolio_identity as identity
from test_portfolio import OWNER, ask, choose, finish, update
from test_portfolio_identity import NAME, VERSION, resume, setup_pair

from app.schemas.portfolio import Resume

catalog = identity.catalog

UNKNOWN = (
    "哪些项目还没上线？",
    "哪些项目已完成但没有确认上线？",
    "哪些项目待确认上线？",
    "哪些已完成但未上线？",
    "还没有确认上线的项目有哪些？",
    "上线状态未确认的工作区有哪些？",
    "哪些项目尚未发布？",
)


@pytest.fixture
def records(catalog):
    v = update(catalog)
    _, rain, leaf, _, word, *_ = v.snapshot.areas
    v = choose(catalog, v, rain)
    v = finish(catalog, v, word, project_wide=True, status="settled", release="V1.1", released=True)
    v = finish(catalog, v, leaf, status="finished", release="V7.5")
    return v


@pytest.mark.parametrize("detail", [False, True])
@pytest.mark.parametrize("question", UNKNOWN)
def test_unconfirmed_is_not_a_negative_fact(catalog, records, detail, question):
    context = records.snapshot.areas[1] if detail else None
    text = ask(catalog, records, question, context)
    assert "叶片" in text and "V7.5" in text and "确认" in text
    assert "不能" in text or "不足" in text
    assert all(term not in text for term in ("雨线", "文集", "V1.1", "已上线"))
    assert catalog.index(OWNER) == records and catalog.reader.calls == 1


@pytest.mark.parametrize(
    "question",
    [
        "哪些项目没完成？",
        "哪些项目没有在做？",
        "未完成的项目有哪些？",
        "不在做的工作区有几个？",
        "有多少个项目尚未完成？",
        "哪些项目还在做但已经上线？",
        "哪些项目未完成却已上线？",
        "哪些项目今天上线了？",
        "哪些项目未在做且未上线？",
        "哪些是我上周在做的项目？",
        "我去年有多少个在做的项目？",
        "我今年在做哪些？",
        "哪些项目已确认没上线？",
    ],
)
def test_no_complement_or_silent_loss_of_conditions(catalog, records, question):
    for where in (None, records.snapshot.areas[1]):
        text = ask(catalog, records, question, where)
        assert "无法" in text or "不足" in text
        assert all(name not in text for name in ("文集", "叶片", "雨线", "晴页", "登记了"))


def test_positive_and_count_units(catalog, records):
    v = records
    for q in ("有多少个项目已上线？", "已上线的项目有多少？", "一共有几个已上线的项目？"):
        text = ask(catalog, v, q)
        assert "1" in text and "上线" in text and "登记" not in text and "4 个项目" not in text
    for q in ("哪些项目已上线？", "已完成且已上线的项目有哪些？"):
        text = ask(catalog, v, q)
        assert "文集" in text and "V1.1" in text and "叶片" not in text
    assert "雨线" in ask(catalog, v, "在做哪些？")
    assert "4 个项目" in ask(catalog, v, "有多少个项目？")
    for q in ("哪些已完成？", "哪些项目已完成？"):
        text = ask(catalog, v, q)
        assert "叶片" in text and "文集" in text and "雨线" not in text
    assert "2" in ask(catalog, v, "几个项目完成了？")
    assert "1" in ask(catalog, v, "几个项目还没确认上线？")
    v = finish(catalog, v, v.snapshot.areas[0], released=True)
    text = ask(catalog, v, "有多少个项目已上线？")
    assert "1" in text and "工作区" in text and "2 个项目" not in text
    assert catalog.index(OWNER) == v and catalog.reader.calls == 1


def test_single_question_and_names(catalog, records):
    v = records
    _, rain, leaf, _, word, *_ = v.snapshot.areas
    for q in (
        "这个工作区还没有确认上线吗？",
        "这个项目没完成吗？",
        "目前在做吗？",
        "这个工作区有哪些未上线的版本？",
    ):
        msg = ask(catalog, v, q, rain)
        assert "雨线" in msg and "叶片" not in msg and "文集" not in msg
        assert "无法" in msg
    assert "上线" in ask(catalog, v, "是否上线？", rain)
    assert "V1.1" in ask(catalog, v, "这个项目还未上线吗？", word)
    assert "已上线" in ask(catalog, v, "文集有没有上线？")
    for q in ("叶片还没上线吗？", "叶片待确认上线吗？", "叶片尚未完成吗？", "叶片有没有上线？"):
        msg = ask(catalog, v, q)
        assert "叶片" in msg and "V7.5" in msg and "文集" not in msg
    for q in ("请帮我把没上线的项目标为在做", "移除还没有确认上线的项目", "帮我确认上线"):
        assert "没有改动" in ask(catalog, v, q, leaf)
    assert catalog.index(OWNER) == v and catalog.reader.calls == 1


def test_after_restart_no_current_release_inferred(catalog, records):
    v = records
    word = v.snapshot.areas[4]
    v = catalog.resume(
        OWNER,
        Resume(
            area=word.id, revision=v.revision, confirm=True, confirmed_at=v.milestones[0].confirmed_at
        ),
    )
    assert "V1.1" not in ask(catalog, v, "哪些项目已上线？")
    assert "V1.1" not in ask(catalog, v, "哪些项目没上线？")
    assert "0" in ask(catalog, v, "有多少个项目已上线？")
    current = ask(catalog, v, "这个项目还没上线吗？", word)
    assert "当前" in current and ("无法" in current or "不能" in current)
    assert "V1.1" in ask(catalog, v, "上次版本？", word)
    v = resume(catalog, v, v.snapshot.areas[2])
    assert "V7.5" not in ask(catalog, v, "哪些项目待确认上线？")


def test_name_scope_and_previous_decisions(catalog):
    v, a, b = setup_pair(catalog)
    question = NAME + "还没上线吗？"
    assert "同名" in ask(catalog, v, question)
    assert VERSION in ask(catalog, v, question, a)
    assert VERSION not in ask(catalog, v, question, b)
    assert VERSION not in ask(catalog, v, "文集的" + question, b)
    assert "同名" in ask(catalog, v, "工具箱的" + question, b)
    assert catalog.index(OWNER) == v and catalog.reader.calls == 1


@pytest.mark.parametrize(
    "question",
    [
        "哪些项目已确认在做？",
        "我在做哪些项目？",
        "我现在在做哪些项目？",
        "我正在做哪些项目？",
        "我目前在做的项目有哪些？",
        "我确认在做的是哪些项目？",
        "哪些项目我已经确认过在做？",
        "本人确认在做的项目有哪几个？",
        "哪些项目是我正在做的？",
        "我目前还有哪些在做的项目？",
    ],
)
def test_affirmative_working_does_not_require_a_bare_keyword(catalog, records, question):
    for item in (None, records.snapshot.areas[2]):
        message = ask(catalog, records, question, item)
        assert "雨线" in message and "文集" not in message and "叶片" not in message


@pytest.mark.parametrize(
    "question",
    [
        "我已完成的项目有哪些？",
        "我目前已确认完成的项目有哪些？",
        "哪些项目已经完成？",
        "我现在已经完成了哪些项目？",
    ],
)
def test_confirmed_finish_summary(catalog, records, question):
    for item in (None, records.snapshot.areas[1]):
        message = ask(catalog, records, question, item)
        assert "叶片" in message and "文集" in message and "雨线" not in message


def test_confirmation_does_not_consume_a_negation_or_authorize_commands(catalog, records):
    for q in ("我还没确认上线的项目有哪些？", "我已完成但尚未确认上线的项目有哪些？"):
        reply = ask(catalog, records, q)
        assert "叶片" in reply and "文集" not in reply and "不能" in reply
    assert "V1.1" in ask(catalog, records, "我已经确认上线的项目有哪些？")
    assert "V1.1" in ask(catalog, records, "我有没有已上线的项目？")
    assert "V7.5" in ask(catalog, records, "叶片已确认上线吗？")
    for q in ("我没在做哪些项目？", "我上周确认在做的项目有哪些？", "我给同事做完的项目有哪些？"):
        reply = ask(catalog, records, q)
        assert "雨线" not in reply and "叶片" not in reply and "文集" not in reply
    for q in ("帮我把未上线的项目标为在做", "我已确认，把雨线改成已完成", "请移除我已完成的项目"):
        assert "没有改动" in ask(catalog, records, q)
    assert catalog.index(OWNER) == records and catalog.reader.calls == 1
