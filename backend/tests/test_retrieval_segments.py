"""Invented Chinese questions and counterexamples, without a database or service."""

import pytest

from app.services.retrieval_intent import analyze
from app.services.retrieval_match import matcher
from app.services.retrieval_segments import bind, probe, time_fits
from app.services.retrieval_types import Plan


def _make(query, **kw):
    plan = analyze(query, **kw)
    p = probe(plan)
    assert p is not None and 1 <= len(p.hints) <= 2
    assert query not in repr(p)
    return p


@pytest.mark.parametrize(
    "question,source,wrong",
    [
        ("请问旧城餐馆几点开门", "旧城餐馆每天九点开门。", "新城餐馆每天九点开门。"),
        (
            "请问北门展馆夜间寄存双肩包有啥要求",
            "北门展馆对夜间双肩包寄存的要求是实名。",
            "北门展馆夜间寄存行李箱有实名要求。",
        ),
        (
            "麻烦看看松溪车站周末预约停靠吗",
            "松溪车站周末可以预约临时停靠。",
            "松溪车站周末可以预约出行。",
        ),
        (
            "谁知道银湾乐队大雨天还照常排练吗",
            "银湾乐队大雨天的排练照常进行。",
            "银湾乐队大雨天的演出照常进行。",
        ),
        (
            "问一下水杉花园航拍照片怎么找回来",
            "水杉花园提供航拍图片找回来的入口。",
            "水杉花园提供航拍视频找回来的入口。",
        ),
        (
            "《观月阁》周末陶艺课程几点开课",
            "观月阁周末的陶艺课程9:30开课。",
            "观星阁周末的陶艺课程9:30开课。",
        ),
    ],
)
def test_recover_discontinuous_phrases_only_with_all_objects(question, source, wrong):
    p = _make(question)
    result = bind(p, source)
    assert result
    local, indirect = result
    assert not indirect
    assert any(h in source for h in p.hints)
    assert local.must == analyze(question).must
    assert local.query == question
    assert matcher(local)(title="", body=source)
    assert not bind(p, wrong)


@pytest.mark.parametrize(
    "query,good,bad",
    [
        ("青木仓库为什么不允许叉车过桥", "青木仓库不允许叉车过桥。", "青木仓库允许叉车过桥。"),
        ("西洋旅社允许携带宠物", "西洋旅社允许携带宠物。", "西洋旅社不允许携带宠物。"),
        (
            "帮我核对下雾台风机必须断电维护的规定",
            "雾台风机必须断电维护。",
            "雾台风机不是必须断电维护。",
        ),
        ("青藤滑雪场客流量下降12%那件事", "青藤滑雪场客流量降低12%。", "青藤滑雪场客流量上升12%。"),
        (
            "北港库区叉车限重提高到8吨时有什么要求",
            "北港库区要求叉车限重提高到8吨时复检。",
            "北港库区叉车限重提高到8克，要求另运1吨。",
        ),
        (
            "白石机房备用泵功率5 MW那件事",
            "白石机房备用泵的功率是5 MW。",
            "白石机房备用泵的功率是5 mW。",
        ),
        (
            "蓝庭传感器KX-3告警延迟降到80 ms这个事",
            "蓝庭传感器KX-3的告警延迟降到80 ms。",
            "蓝庭传感器KX-30的告警延迟降到80 ms。",
        ),
    ],
)
def test_explicit_requirements_are_rechecked_in_one_sentence(query, good, bad):
    p = _make(query)
    result = bind(p, good)
    assert result and result[0].must == analyze(query).must
    assert not bind(p, bad)
    assert not bind(p, bad + "。" + good)


def test_an_anchor_is_literal_and_never_supplied_by_a_heading():
    p = _make("夜间渡口轮渡因大雾停航几天", anchors=("夜间渡口",))
    assert bind(p, "夜间渡口的轮渡因大雾停航三天。")
    assert not bind(p, "轮渡因大雾停航三天。")
    assert not bind(p, "夜间渡口发布公告。轮渡因大雾停航三天。")
    assert not bind(p, "夜间渡口的轮渡因大雾停航三小时。")
    assert not bind(p, "夜间渡口发布公告. 轮渡因大雾停航三天。")


def test_do_not_drop_proof_conditions_that_are_not_present_in_the_alias_group():
    p = _make("帮我核对青潭博物馆改版后笔记指向哪里")
    assert bind(p, "青潭博物馆修改目录后笔记引用第二章。")
    assert not bind(p, "青潭博物馆修改目录后引用第二章。")


def test_only_a_partial_reading_with_a_verb_root_is_a_lead():
    p = _make("成光快递能寄到哪儿")
    assert bind(p, "成光快递能够寄往北方。")[1] is True
    assert not bind(p, "成光快递只在北方收件。")
    p = _make("清光剧院能开几天")
    assert not bind(p, "清光剧院关闭三天。")


def test_do_not_piece_together_subject_or_measurement_from_other_clauses():
    p = _make("请问枫林小院果树移栽要在几月动工")
    assert not bind(p, "小院果树移栽和枫林桥梁都在五月动工。")
    p = _make("西坡水库库容提高20%那件事")
    assert not bind(p, "西坡水库水位提高20%，库容维持不变。")
    p = _make("请问天原商店什么时候停止向龙川果园收购青梅")
    assert not bind(p, "龙川果园停止向天原商店收购青梅。")


@pytest.mark.parametrize(
    "query,yes,no",
    [
        ("夜航暂停几天", "夜航暂停三天", "暂停三小时"),
        ("维修要多少天", "7 天内完工", "7 分钟内完工"),
        ("审批几个工作日", "两个工作日内", "2 个自然日内"),
        ("审批多少个自然日", "5 个自然日内", "5 工作日内"),
        ("借用几个月", "可借两个月", "每年二月"),
        ("每年几月清点", "每年12月份", "要等12个月"),
        ("等几个小时", "2 小时", "二十分钟"),
        ("充电几分钟", "30分钟", "30秒"),
        ("首字延迟几毫秒", "实测 120 ms", "实测 120 s"),
        ("等待几秒", "1.5 秒", "150毫秒"),
        ("几点营业", "上午 09:30", "共营业九小时"),
        ("开船几天后到", "开船三天后到", "开船三天前到"),
        ("旅店入住以前停车收费吗", "入住前不收费", "入住后不收费，退房前可停车"),
        ("退房之后还能取件吗", "退房以后可取件", "退房以前取件"),
        ("入场前需要查票吗", "入场之前查票", "入场后查票"),
        ("下单后几天能签收", "提交订单后两天内送达", "发货后两天内送达"),
        ("等待 3 天", "等待3天", "等待13天"),
        ("运行两个小时", "运行 2 个小时", "运行 12 个小时"),
        ("等三天后再取件", "3天以后取件", "三天之前取件"),
        ("停运要几天", "停运三天", "4月3日停运三小时"),
        ("停运要几天", "停运三天，票据保管六小时", "停运一小时，票据保管三天"),
        ("入住以前可以寄存吗", "入住之前可以寄存", "入住后可以寄存，退房前须取回"),
    ],
)
def test_time_is_scoped_to_the_requested_measure_or_event(query, yes, no):
    assert time_fits(query, yes)
    assert not time_fits(query, no)


def test_do_not_turn_an_outline_or_a_history_request_into_a_time_assertion():
    assert time_fits("维修需要几天", "维修流程提纲")
    assert time_fits("怎么恢复以前的索引", "索引回滚步骤")
    assert time_fits("当前支持后端同步吗", "支持同步")
    assert time_fits("XR-20s 支持导出吗", "XR-20s 支持导出")
    assert time_fits("需要提前预约吗", "支持现场办理")
    assert not time_fits("停运要几天", "停运费用 200 元")
    assert not time_fits("入住以前停车", "停车免费")
    assert not time_fits("停运要几天", "停运讨论提纲，预计三小时恢复")


@pytest.mark.parametrize(
    "query,broad,precise,opposite",
    [
        (
            "改版后笔记指向哪里？",
            "修改目录后指向新位置。",
            "笔记修改目录后指向第二章原句。",
            "改版前笔记指向旧位置。",
        ),
        (
            "推迟后的截止日是哪天？",
            "核定日期已改为八月二十日。",
            "截止日已推迟到八月二十日。",
            "推迟前截止日为七月十日。",
        ),
        (
            "修订后附录在哪？",
            "调整结构后移至末尾。",
            "附录更新后位于第五章。",
            "修订前位于第三章。",
        ),
    ],
)
def test_change_of_state_does_not_require_the_exact_time_adjunct(query, broad, precise, opposite):
    # Specificity is checked separately when choosing between related and result.
    assert time_fits(query, broad)
    assert time_fits(query, precise)
    assert not time_fits(query, opposite)
    assert not time_fits(query, "尚无定论。")


def test_do_not_reinterpret_ambiguous_and_unrecognised_negative_queries():
    assert probe(Plan("它呢", clarify="请指明对象")) is None
    assert probe(Plan("上次查过的材料", "history", (("上次查过的材料",),))) is None
    assert probe(Plan("银杏果园严禁采摘", groups=(("银杏果园严禁采摘",),))) is None
    assert probe(Plan("松林", groups=(("松林",),))) is None


def test_long_repetition_is_bounded_without_dropping_the_unmatched_suffix():
    phrase = "云霞" * 70
    p = _make(phrase)
    body = "云霞" * 160
    local, indirect = bind(p, body)
    assert local.groups == ((phrase,),) and not indirect
    assert not bind(_make(phrase[:-1] + "鹊"), body)
    assert not bind(p, body + "霞")
    assert not time_fits("需要" * 68 + "等候几天", "等候三小时")


@pytest.mark.parametrize(
    "query,accepted,rejected",
    [
        (
            "水杉馆周日能不能去",
            "水杉馆星期天闭馆。",
            ("水杉馆周六开放。", "水杉馆周日可以退票。", "水杉馆周日有人值班，周六开放。"),
        ),
        (
            "晴川公园礼拜三能去吗",
            "晴川公园周三开门。",
            ("晴川公园星期四开门。", "晴川公园全天开放。"),
        ),
        (
            "蓝原卸载以后数据保留几天",
            "蓝原卸载客户端后数据保留三天。",
            (
                "蓝原安装客户端后数据保留三天。",
                "蓝原卸载前数据保留三天。",
                "蓝原数据保留三天。",
                "蓝原卸载后数据保留三小时。",
            ),
        ),
        (
            "蓝原卸载插件后文件还在吗",
            "蓝原插件卸载之后文件还在。",
            (
                "蓝原卸载客户端后文件还在。",
                "蓝原安装插件后文件还在。",
                "蓝原插件还在，卸载应用后文件还在。",
            ),
        ),
        (
            "林海关闭提醒以后还会收到通知吗",
            "林海关掉提醒之后不会收到通知。",
            (
                "林海打开提醒后会收到通知。",
                "林海关闭提醒之前会收到通知。",
                "林海关掉铃声之后还会收到通知。",
                "林海提醒之后会收到通知。",
            ),
        ),
        (
            "云锋打开灯光后屏幕亮吗",
            "云锋开启灯光之后屏幕亮。",
            ("云锋关闭灯光之后屏幕亮。", "云锋开启音响后屏幕亮。", "云锋开启灯光之前屏幕亮。"),
        ),
        (
            "星庭剧场开演之前能退票吗",
            "星庭剧场开场前可以退票。",
            ("星庭剧场开场后可以退票。", "星庭剧场散场前可以退票。", "星庭剧场可以退票。"),
        ),
        (
            "山口开场前多久停止检票",
            "山口开演之前三分钟停止检票。",
            ("山口开演以后十分钟停止检票。", "山口开场前停止检票。"),
        ),
        (
            "荷山租车能花多少钱一个月",
            "荷山租车月费 380 元。",
            (
                "荷山租车年费 380 元。",
                "荷山租车每月三次。",
                "荷山租车月费待定，押金380元。",
                "荷山租车每月更新库存，年费380元。",
                "荷山租车价格380元。",
            ),
        ),
        (
            "秋千社月费多少",
            "秋千社每月收费 18 元。",
            ("秋千社每年收费18元。", "秋千社每月开放20天。"),
        ),
        (
            "山溪展览历时多久",
            "山溪展览持续三个月。",
            ("山溪展览开始于上午九点。", "山溪展览花费3万元。"),
        ),
    ],
)
def test_local_event_requires_the_action_object_and_time(query, accepted, rejected):
    p = _make(query)
    assert time_fits(query, accepted)
    result = bind(p, accepted)
    assert result and not result[1]
    assert result[0].must == analyze(query).must
    assert matcher(result[0])(title="", body=accepted)
    for text in rejected:
        assert not time_fits(query, text)
        assert not bind(p, text)


def test_keep_monthly_rates_separate_from_elapsed_time_and_one_off_totals():
    assert time_fits("一个月后取款", "一个月后可以取款")
    assert not time_fits("一个月后取款", "取款月费10元")
    assert not time_fits("一个月以前价格多少", "月费20元")
    assert not time_fits("过去一个月花了多少钱", "月费20元")
    assert not time_fits("装修历时几个月", "装修月费20元")
    assert time_fits("借用一个月多少钱", "每月价格为300元")
    assert not time_fits("借用一个月多少钱", "每月限借三件，单件押金300元")


def test_weekday_and_event_questions_with_an_explicit_anchor():
    p = _make("星溪剧院周日能不能去", anchors=("星溪剧院",))
    assert bind(p, "星溪剧院星期日不开门。")
    assert not bind(p, "河岸剧院星期日不开门。")
    assert not bind(p, "星溪剧院星期一不开门。")
    assert time_fits("周日能不能去", "星期天不营业。")
    assert not time_fits("周日能不能去", "周一不营业。")
    assert not time_fits("开演之前可以换票吗", "开演前可以取票，开演后可以换票。")
    assert not time_fits("安装以后可以导入吗", "未安装客户端后可以导入。")
    assert not time_fits("安装以后可以导入吗", "安装失败后可以导入。")


@pytest.mark.parametrize("ending", ["能去吗", "能不能去"])
def test_lounge_availability_is_not_evidence_of_venue_access(ending):
    query = "石桥展馆周日" + ending
    p = _make(query)
    for text in ("石桥展馆周日休息区可以使用。", "石桥展馆星期天休息室开放。"):
        assert not time_fits(query, text)
        assert not bind(p, text)
    for text in ("石桥展馆星期天闭馆。", "石桥展馆周日休息。", "石桥展馆周日正常开门。"):
        assert time_fits(query, text)
        assert bind(p, text)
