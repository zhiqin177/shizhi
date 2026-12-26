"""The two plans are independent evidence requests, not looser search fragments."""

import pytest

from app.services.retrieval_intent import analyze
from app.services.retrieval_match import matcher, prefixes
from app.services.retrieval_parts import split_question as split
from app.services.retrieval_rank import rank
from app.services.retrieval_types import Plan


def finds(plan, body):
    return matcher(plan)(title="", body=body)


def check_pair(question, first, second, *decoys, anchors=()):
    original = analyze(question, anchors=anchors)
    before = (original.query, original.groups, original.must)
    a, b = split(original)
    assert (original.query, original.groups, original.must) == before
    assert a != b and (a, b) == split(original)
    for plan, source, other in ((a, first, second), (b, second, first)):
        assert plan.intent == "fact" and plan.query and not plan.clarify
        assert plan.groups and all(group and all(group) for group in plan.groups)
        assert not finds(original, source)
        assert finds(plan, source) and not finds(plan, other)
        assert not any(finds(plan, text) for text in decoys)
        needles = prefixes(plan)
        assert not needles or any(word.casefold() in source.casefold() for word in needles)
        hit = rank(plan, title="", body=source)
        assert not hit.related and source[hit.start : hit.end] == source
    return a, b


@pytest.mark.parametrize(
    "question,first,second",
    [
        ("橙岭班车在哪儿坐，最后到哪儿", "橙岭班车在东岗上车。", "橙岭班车终点是南台。"),
        ("橙岭班车从哪里上车，到哪里下车？", "橙岭班车在东岗上车。", "橙岭班车在西溪下车。"),
        ("橙岭班车的上车点和下车点分别在哪里？", "橙岭班车上车点是东岗。", "橙岭班车下车点是南台。"),
        ("橙岭班车从哪上车到哪下车？", "橙岭班车在东岗上车。", "橙岭班车在南台下车。"),
        ("橙岭班车终点在哪儿，从哪里上车？", "橙岭班车终点是西溪。", "橙岭班车在东岗上车。"),
        ("橙岭班车在哪上车，终点在哪？", "橙岭班车在东岗上车。", "橙岭班车终点是南台。"),
    ],
)
def test_directions_have_separate_sources_and_gaps(question, first, second):
    a, b = check_pair(question, first, second, "橙岭货车在东岗上车，终点为西溪。")
    assert "橙岭班车" in a.query and "橙岭班车" in b.query
    assert [any(finds(p, t) for t in [first]) for p in (a, b)] == [True, False]


def test_day_applies_to_both_directions():
    a, b = check_pair(
        "周日岚桥接驳车在哪上车，在哪下车？",
        "岚桥接驳车周日在松堤上车。",
        "岚桥接驳车周日在苇岸下车。",
        "岚桥接驳车周六在北门上车、南门下车。",
        "岚桥接驳车在松堤上车。",
    )
    assert all("周日" in p.query for p in (a, b))


@pytest.mark.parametrize(
    "question,first,second,wrong",
    [
        (
            "芦笛厅晚场的温度和湿度分别是多少？",
            "芦笛厅晚场温度为21度。",
            "芦笛厅晚场湿度是45%。",
            "芦笛厅早场湿度是55%。",
        ),
        (
            "沙洲测验的准确率、召回率各是多少？",
            "沙洲测验正确率是93%。",
            "沙洲测验查全率是86%。",
            "沙洲测验精确率是75%。",
        ),
        (
            "林径夜跑的里程多少，爬升多少？",
            "林径夜跑里程是7公里。",
            "林径夜跑爬升为80米。",
            "林径晨跑爬升为230米。",
        ),
        (
            "青巷夜场，入场人数和票价分别是多少？",
            "青巷夜场入场人数为90人。",
            "青巷夜场票价为30元。",
            "青巷日场票价为10元。",
        ),
        (
            "香杉赛的参与人数和平均耗时各多少？",
            "香杉赛参与人数为85人。",
            "香杉赛平均耗时为25分钟。",
            "香杉赛最低耗时为14分钟。",
        ),
        (
            "溪桥讲座有多少人到场，持续了多久？",
            "溪桥讲座到场人数为45人。",
            "溪桥讲座持续了2小时。",
            "溪桥讲座报名人数为67人。",
        ),
        (
            "丰林服务的费用与时限分别是多少？",
            "丰林服务费用为23元。",
            "丰林服务时限为3个工作日。",
            "丰林活动时限为2天。",
        ),
        (
            "槐湾设备的上传速度和下载速度各是多少？",
            "槐湾设备上传速度为5 MB/s。",
            "槐湾设备下载速度为20 MB/s。",
            "槐湾设备数据回传速度为8 MB/s。",
        ),
        (
            "玉湖展会的报名人数和到场人数分别是多少？",
            "玉湖展会报名人数为62人。",
            "玉湖展会到场人数是58人。",
            "玉湖展会获奖人数为4人。",
        ),
        (
            "长堤补证费用多少，办理时限多长？",
            "长堤补证费用为80元。",
            "长堤补证办理时限是3天。",
            "长堤补证公示时限是5天。",
        ),
        (
            "长堤补证要多少钱，多久能办好？",
            "长堤补证收费80元。",
            "长堤补证3天办结。",
            "长堤补证30天内申请。",
        ),
        (
            "问渠课堂的费用及期限是什么？",
            "问渠课堂费用为30元。",
            "问渠课堂期限为7天。",
            "问渠展览期限为2天。",
        ),
        (
            "青禾赛有多少人报名，又有多少人到场？",
            "青禾赛报名了68人。",
            "青禾赛到场59人。",
            "青禾赛获奖10人。",
        ),
        (
            "春山馆的首班时间和末班时间分别是什么时候？",
            "春山馆首班时间为6点。",
            "春山馆末班时间是19点。",
            "春山馆营业时间为10点。",
        ),
        (
            "桂池活动的报名费和报名截止日期分别是什么？",
            "桂池活动报名费为60元。",
            "桂池活动报名截止日是6月8日。",
            "桂池活动比赛截止日是7月3日。",
        ),
        (
            "北角退款手续费多少，多久能到账？",
            "北角退款手续费是2元。",
            "北角退款3个工作日内到账。",
            "北角退款审核需要3个工作日。",
        ),
        (
            "清河泵整机多重，水箱多大？",
            "清河泵整机重4千克。",
            "清河泵水箱容积为4升。",
            "清河泵水箱重4千克。",
        ),
    ],
)
def test_two_facets_remain_bound_to_their_event_or_object(question, first, second, wrong):
    check_pair(question, first, second, wrong)


def test_explicit_name_model_and_condition_are_required_twice():
    a, b = check_pair(
        "晴沙 2.0 在 5 mW 下的延迟和吞吐量分别是多少？",
        "晴沙 2.0 在5 mW下的时延为5 ms。",
        "晴沙 2.0 在5 mW下的吞吐率为30 MB/s。",
        "晴沙 2.0 在5 MW下的延迟为7 ms。",
        "晴沙 2.01 在5 mW下的吞吐量为90 MB/s。",
        "杏雨 2.0 在5 mW下的延迟为9 ms。",
        anchors=("晴沙",),
    )
    for p in (a, b):
        assert set(p.must) >= {"晴沙", "2.0", "5 mW"}


def test_question_units_are_not_shared_unlike_a_model_constraint():
    a, b = check_pair(
        "虹岩泵 R8 的功耗多少 W，时延多少 ms？",
        "虹岩泵 R8 功耗为6 W。",
        "虹岩泵 R8 时延为4 ms。",
        "虹岩泵 R8 功耗为6 mW。",
        "虹岩泵 R8 时延为4 s。",
        "虹岩泵 R80 时延为4 ms。",
    )
    assert a.must == ("R8", "W")
    assert b.must == ("R8", "ms")


@pytest.mark.parametrize(
    "unit,answer,wrong",
    [("小时", "3小时", "45分钟"), ("个工作日", "4个工作日", "5天"), ("天", "2天", "5分钟")],
)
def test_a_duration_question_cannot_be_stretched_to_another_unit(unit, answer, wrong):
    a, b = check_pair(
        f"桃溪退款手续费多少，几{unit}能到账？",
        "桃溪退款手续费为3元。",
        f"桃溪退款在{answer}内到账。",
        f"桃溪退款在{wrong}内到账。",
        f"桃溪退款在{answer}内通过审核。",
    )
    assert unit.removeprefix("个") not in a.must
    assert unit.removeprefix("个") in b.must


def test_units_are_scoped_to_the_correct_measurement():
    a, b = check_pair(
        "“松岚泵”的整机重多少千克，水箱容量多少升？",
        "松岚泵整机重4千克。",
        "松岚泵水箱容积是4升。",
        "松岚泵整机重4克。",
        "松岚泵水箱容量4毫升。",
        "新款泵整机重4千克。",
    )
    assert "松岚泵" in a.must and "松岚泵" in b.must
    assert "升" not in a.query and "千克" not in b.query


@pytest.mark.parametrize(
    "q",
    [
        "木栈组拿了星光奖吗？",
        "红藤是否允许上传和下载？",
        "白沙泵在 30 °C 和 40% 湿度下的功耗是多少？",
        "存放温度和湿度是否达标？",
        "苍苔费用和时限的关系是什么？",
        "云杉班车从东站到北站多少钱？",
        "蓝海泵的重量和红山泵的容量是多少？",
        "站台车在哪上车，另一辆车在哪下车？",
        "榆桥班车周六在哪上车，周日在哪下车？",
        "春季班和秋季班的费用分别是多少？",
        "苍松 A1/B1 的功耗和重量各是多少？",
        "苍松 A1 vs B1 的功耗和重量各是多少？",
        "苍松专业版比基础版的功耗和重量分别多大？",
        "苍松服务和鹿鸣服务的费用和时限分别是多少？",
        "新星 A1 和 B2 的延迟和吞吐量分别是多少？",
        "星岩旧版的时限和费用分别是多少？",
        "比较两种型号的速度和功耗。",
        "苍池的温度和湿度差多少？",
        "延迟和延时是多少？",
        "延迟和功耗是多少？",
        "苍池的温度、湿度和水深各是多少？",
        "春日的费用，时限，人数分别是多少？",
        "青巷的费用，在下雨的条件下，时限分别是多少？",
        "松子项目要多少钱，梨子项目的时限呢？",
        "第一版的费用和时限是多少？",
        "栈桥的费用和价格是多少？",
        "山塘的开始时间和结束时间相差多久？",
        "湖泵的重量和容量换算成什么？",
        "青沙补证时限多久，多久能办好？",
        "蓝谷的费用是 30 元，时限是 7 天吗？",
        "只问橙岭上车点，不问下车点。",
        "不要费用，只看时限。",
        "花溪的费用或时限是多少？",
        "青雀的费用和时限说明.md",
        "“收取费用和时限”",
        "晚场温度是多少，为什么？",
        "春晖站的上车点和上车地点在哪里？",
        "白兰泵重 5 kg，还是 6 kg？",
    ],
)
def test_keep_single_relationships_unknown_scope_and_other_requests_intact(q):
    assert split(analyze(q)) == ()


@pytest.mark.parametrize(
    "plan",
    [
        Plan("竹里服务的费用和时限是多少？", intent="history"),
        Plan("竹里服务的费用和时限是多少？", intent="outline"),
        Plan("竹里服务的费用和时限是多少？", clarify="具体指哪种？"),
        Plan("竹里服务的费用和时限是多少？", must=("另一项目",)),
        Plan("竹里服务的费用和时限是多少？", groups=((),)),
        Plan("竹里服务的费用和时限是多少？", groups=(("未授权",),)),
    ],
)
def test_no_untracked_constraints_or_clarification_are_lost(plan):
    assert split(plan) == ()
