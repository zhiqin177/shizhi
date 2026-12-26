"""Synthetic replies against the five fixed sentences. No providers or stored results."""

import json

import pytest

from app.services import workspace_proof as proof

SHORT = (
    "选段摘记已经通过验收。",
    "原句定位已通过内部自检，待验收。",
    "验证插入目录后旧摘记能否回到原句。",
    "不是，尚未确定截止日期。",
    "只对应一个项目。",
)


def response(answers):
    return json.dumps(
        {
            "points": [
                {"key": f"Q{i}", "ref": f"P{i}", "quote": quote, "answer": answer}
                for i, (quote, answer) in enumerate(zip(proof.ARTICLE, answers, strict=True), 1)
            ]
        },
        ensure_ascii=False,
    )


@pytest.mark.parametrize(
    "question,claim",
    [
        (4, "不是，截止日定在下周一。"),
        (2, "原句定位待验收，今天已正式上线。"),
        (1, "选段摘记已通过读者验收，整款产品已交付。"),
        (1, "选段摘记验收失败。"),
        (2, "原句定位内部自检失败，待读者验收。"),
        (2, "原句定位待验收，实际上读者已签收。"),
        (3, "插入目录后旧摘记一定能回到原句。"),
        (3, "插入目录后旧摘记还能回到原句。"),
        (3, "验证插入目录后旧摘记能否回到原句。结果已通过。"),
        (4, "截止日未定，但必须明天前交付。"),
        (4, "不是截止日未定。"),
        (4, "不是。已确定下个月底交付。"),
        (5, "同一个项目，另有四个分项目。"),
        (5, "五个执行会话只对应一个项目。"),
    ],
)
def test_exact_quote_cannot_authorize_extra_claims(question, claim):
    answers = list(SHORT)
    answers[question - 1] = claim
    with pytest.raises(ValueError, match="bad claim or evidence"):
        proof.inspect(response(answers))


@pytest.mark.parametrize(
    "answers",
    [
        SHORT,
        proof.ARTICLE,
        (
            "选段摘记。",
            "刚通过内部自检，仍在等待读者验收。",
            "要验证插入目录后，旧摘记是否还能回到原句。",
            "不是。周五只是讨论时间，截止日期尚未确定。",
            "三个执行会话对应同一个项目。",
        ),
        (
            "已通过读者验收的是选段摘记。",
            "原句定位已通过自检，还没通过读者验收。",
            "插入目录后，旧摘记还能否回到原句？",
            "截止日未定，周五只是一次讨论。",
            "只算 1 个项目，镜像记录不另算。",
        ),
        (
            "选段摘记功能已验收。",
            "原句定位刚通过了内部自检，但还在等读者验收。",
            "下一步验证的是插入目录后，旧摘记是否仍能定位到原句。",
            "周五不是截止日。团队尚未确定截止日期。",
            "这些会话都属于同一项目。",
        ),
    ],
)
def test_supported_short_answers_do_not_need_to_repeat_the_quote(answers):
    points = proof.inspect(response(answers))
    assert tuple(p.answer for p in points) == answers
    assert tuple(p.quote for p in points) == proof.ARTICLE
    assert tuple(p.ref for p in points) == ("P1", "P2", "P3", "P4", "P5")
