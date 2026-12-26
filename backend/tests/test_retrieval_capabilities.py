"""Open ability questions keep the object and filters, without assuming a verdict."""

import pytest
from library_support import call, upload

from app.services.retrieval_intent import analyze
from app.services.retrieval_match import matcher


@pytest.mark.parametrize(
    "question",
    [
        "云岭卡能不能转移积分？",
        "云岭卡能转移积分吗？",
        "云岭卡可以转移积分不？",
        "云岭卡可以转移积分不",
        "云岭卡转移积分行吗？",
        "云岭卡转移积分，行吗",
        "云岭卡是否允许转移积分？",
        "云岭卡各版本能转移积分吗？",
        "云岭卡的所有版本能不能转移积分？",
        "云岭卡全部版本可以转移积分不？",
        "云岭卡每个版本转移积分行吗？",
        "云岭卡各渠道都能转移积分吗？",
    ],
)
def test_ability_is_open_but_the_subject_and_action_are_required(question):
    plan = analyze(question)
    assert plan.query == question and plan.intent == "fact"
    check = matcher(plan)
    for verb in ("可以", "允许", "不允许", "无法", "不能"):
        assert check(title="云岭卡", body=f"顾客{verb}转移积分。")
    assert not check(title="星帆卡", body="顾客允许转移积分。")
    assert not check(title="云岭卡", body="只允许转移余额。")
    assert not check(title="云岭卡", body="可以领取积分。")


@pytest.mark.parametrize(
    "q",
    [
        "它能不能领取奖牌？",
        "这个版本能领取奖牌吗？",
        "这款产品可以领取奖牌不？",
        "这个版本领取奖牌行吗？",
        "它领取奖牌行吗？",
        "领取奖牌行吗？",
        "可以领取奖牌不",
    ],
)
def test_question_tail_is_not_part_of_the_object(q):
    plan = analyze(q)
    assert plan.intent == "fact" and plan.query == q
    check = matcher(plan)
    assert check(title="", body="参赛者可领取奖牌。")
    assert check(title="", body="参赛者不可领取奖牌。")
    assert not check(title="", body="参赛者可领取证书。")


@pytest.mark.parametrize(
    "q,subject,action",
    [
        ("晴石能预约座位吗？", "晴石", "预约座位"),
        ("橙桥实体店版能开具发票吗？", "橙桥实体店版", "开具发票"),
        ("白夜专业版换卡行吗？", "白夜专业版", "换卡"),
        ("晨露展能携带饮料吗？", "晨露展", "携带饮料"),
        ("小亭网店版领取优惠券行吗？", "小亭网店版", "领取优惠券"),
        ("竹雨钱包办理退票行吗？", "竹雨钱包", "办理退票"),
        ("潮汐储能能更换电池吗？", "潮汐储能", "更换电池"),
        ("白岭智能能设置闹钟吗？", "白岭智能", "设置闹钟"),
    ],
)
def test_a_real_subject_survives_even_next_to_a_modal(q, subject, action):
    check = matcher(analyze(q))
    assert check(title=subject, body="暂时无法" + action + "。")
    assert not check(title=subject[:-1], body="暂时无法" + action + "。")
    assert not check(title=subject, body="可领取材料。")


@pytest.mark.parametrize(
    "q,yes,no",
    [
        ("周日能补领号码牌吗？", "周日允许补领号码牌。", "周五允许补领号码牌。"),
        ("离线时能不能签署文件？", "离线可以签署文件。", "联网可以签署文件。"),
        ("石泉卡付费后能开具发票吗？", "石泉卡付费后无法开具发票。", "石泉卡免费开具发票。"),
        (
            "青竹 R8 可以下载 5 MB 文件不？",
            "青竹 R8 不能下载 5 MB 文件。",
            "青竹 R80 允许下载 5 MB 文件。",
        ),
        ("青竹 R8 能下载 5 MB 文件吗？", "青竹 R8 可以下载 5 MB 文件。", "青竹 R8 可下载 5 Mb 文件。"),
        ("青竹 v2.0 离线下载行吗？", "青竹 v2.0 支持离线下载。", "青竹 v2.01 允许离线下载。"),
    ],
)
def test_hard_limits_survive(q, yes, no):
    plan = analyze(q)
    assert plan.query == q
    check = matcher(plan)
    assert check(title="", body=yes)
    assert not check(title="", body=no)


@pytest.mark.parametrize(
    "claim,other",
    [
        ("不能转移积分", "能转移积分"),
        ("不可以转移积分", "可以转移积分"),
        ("不允许转移积分", "允许转移积分"),
        ("不支持转移积分", "支持转移积分"),
        ("禁止转移积分", "可以转移积分"),
        ("仅允许转移积分", "允许转移积分"),
        ("只能转移积分", "能转移积分"),
        ("只支持转移积分", "支持转移积分"),
    ],
)
def test_closed_condition_does_not_become_an_open_modal(claim, other):
    for tail in ("", "吗？"):
        check = matcher(analyze("飞泉" + claim + tail))
        assert check(title="飞泉", body=claim)
        assert not check(title="飞泉", body=other)
        assert not check(title="飞泉", body=claim[:-2] + "余额，" + other)


@pytest.mark.parametrize(
    "word", ["运行", "执行", "通行", "发行", "步行", "出行", "旅行", "银行", "可行"]
)
def test_final_xing_may_belong_to_a_word(word):
    plan = analyze("青鸾" + word + "吗？")
    check = matcher(plan)
    assert check(title="", body="青鸾" + word)
    assert not check(title="", body="青鸾" + word[:-1])


@pytest.mark.parametrize(
    "q",
    [
        "《我能做什么》能领取奖牌吗？",
        "《我能做什么》可以领取奖牌不？",
        "《我能做什么》领取奖牌行吗？",
    ],
)
def test_title_text_cannot_become_a_modal(q):
    plan = analyze(q)
    assert plan.must == ("我能做什么",) and plan.query == q
    check = matcher(plan)
    assert check(title="我能做什么", body="不可领取奖牌。")
    assert not check(title="我做什么", body="不可领取奖牌。")


def test_quoted_object_and_hinted_subject_remain_literal():
    q = "麦岸可以「复制通行证」不？"
    plan = analyze(q, anchors=("麦岸", "无关"))
    assert plan.must == ("麦岸", "复制通行证") and plan.query == q
    check = matcher(plan)
    assert check(title="麦岸", body="无法复制通行证。")
    assert not check(title="麦岸", body="允许复制另一种通行证。")


@pytest.mark.parametrize(
    "q", ["领取号码牌行吗？", "能领取号码牌吗？", "能不能领取号码牌？", "可以领取号码牌不？"]
)
def test_both_routes_keep_opposite_reports_and_exclude_the_other_object(user, q):
    records = [
        upload(user, f"报告{i}.txt", f"读者{verb}领取号码牌。")["entry"]
        for i, verb in enumerate(("允许", "不能"))
    ]
    upload(user, "对照.txt", "读者允许领取纪念品。")
    expected = {r["id"]: r["body"] for r in records}
    old = call(user, "library", q=q)
    assert {r["id"] for r in old["items"]} == set(expected)
    page = call(user, "library/retrieve", "POST", q=q)
    assert page["status"] == "ok" and not page["choices"]
    assert {h["id"]: h["quote"] for h in page["items"]} == expected


@pytest.mark.parametrize("q", ["它呢？", "它行吗？", "这个版本行吗？", "能不能？"])
def test_subjectless_question_cannot_return_the_entire_library(q):
    plan = analyze(q, anchors=("云岭卡",))
    assert not plan.groups and not plan.must and plan.clarify


@pytest.mark.parametrize("q", ["只看支持下载的资料吗？", "只找允许转移积分的记录吗？"])
def test_requested_restriction_remains_a_filter_even_with_a_question_mark(q):
    claim = "支持下载" if "下载" in q else "允许转移积分"
    check = matcher(analyze(q))
    assert check(title="记录", body=claim)
    assert not check(title="记录", body="不" + claim)


@pytest.mark.parametrize(
    "q",
    [
        "潮汐储能电池能更换电芯吗？",
        "潮汐储能电池能不能更换电芯？",
        "潮汐储能电池可以更换电芯不？",
        "潮汐储能电池更换电芯行吗？",
    ],
)
def test_literal_product_name_in_a_question(q):
    check = matcher(analyze(q))
    assert check(title="潮汐储能电池", body="可更换电芯。")
    assert not check(title="潮汐储电池", body="可更换电芯。")
    assert not check(title="潮汐储能电池", body="可更换外壳。")


def test_capability_may_itself_have_an_all_versions_object():
    q = "镜台能管理所有版本吗？"
    check = matcher(analyze(q))
    assert check(title="镜台", body="可以管理所有版本。")
    assert not check(title="镜台", body="只能管理最新版本。")


@pytest.mark.parametrize("q", ["镜台能管理所有版本的设置吗？", "镜台是否支持同步每个版本的资料？"])
def test_explicit_object_is_not_a_comparison_scope(q):
    plan = analyze(q)
    assert any("版本" in g[0] for g in plan.groups)


@pytest.mark.parametrize("claim", ["不能转移积分", "不允许转移积分", "只允许转移积分"])
def test_all_versions_preserves_a_stated_limitation(claim):
    check = matcher(analyze("所有版本都" + claim + "吗？"))
    assert check(title="松岭版", body="用户" + claim + "。")
    assert not check(title="松岭版", body="用户允许转移积分。")
