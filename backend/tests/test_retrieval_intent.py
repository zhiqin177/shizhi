"""Synthetic query analysis checks. No DB, application, network or session fixtures."""

import pytest

from app.services.retrieval_intent import analyze
from app.services.retrieval_match import matcher


def _terms(query):
    return {term for group in analyze(query).groups for term in group}


@pytest.mark.parametrize(
    ("query", "intent"),
    [
        ("青树 订单", "lookup"),
        ("什么是 RAG？", "fact"),
        ("退货运费是多少？", "fact"),
        ("为什么请求失败？", "fact"),
        ("Word 文件如何导入？", "method"),
        ("怎么恢复旧版设置", "method"),
        ("该如何做用户访谈", "method"),
        ("找访谈的大纲，不要结论", "outline"),
        ("不要提纲，只看实验结论", "fact"),
        ("预算最终拍板了吗？", "decision"),
        ("查看修订前的预算", "history"),
        ("上次查过的订单", "history"),
        ("How to upload a file", "method"),
        ("What is OCR?", "fact"),
    ],
)
def test_intent_separate_from_subject(query, intent):
    plan = analyze(query)
    assert plan.query == query and plan.intent == intent
    assert not plan.clarify


def test_aliases_stay_in_one_group_per_concept():
    plan = analyze("  RAG 检索增强生成的费用是多少？  ")
    assert plan.query == "  RAG 检索增强生成的费用是多少？  "
    assert len(plan.groups) == 2
    assert plan.groups[0][0] == "RAG"
    assert "retrieval augmented generation" in plan.groups[0]
    assert "价格" in plan.groups[1]
    assert "RAG" not in repr(plan)
    assert _terms("何为氢脉冲") == {"氢脉冲"}
    assert analyze("只看提纲").groups == (("提纲",),)


def test_polysemy_requires_a_domain_cue():
    assert _terms("何为 token") == {"token"}
    assert "词元" in _terms("模型上下文 token")
    assert "令牌" not in _terms("模型上下文 token")
    assert "令牌" in _terms("登录 token")
    assert "词元" not in _terms("登录 token")
    assert not {"词元", "令牌"}.intersection(_terms("模型登录 token"))
    assert "token" not in _terms("词元")
    assert "向量" not in _terms("向量场")
    assert "去重" not in _terms("重复播放")
    assert "回滚" not in _terms("如何恢复体力")
    assert "退款" not in _terms("退货")
    assert "延后" not in _terms("改期")


def test_only_explicit_entities_are_required_and_protected_from_intent_parsing():
    hints = ("秋叶", "夏雨", "秋叶提纲", "Horizon", "Pine Coast")
    assert analyze("秋叶提纲的查重方法", anchors=hints).must == ("秋叶提纲",)
    assert analyze("秋叶提纲的查重方法", anchors=hints).intent == "method"
    assert analyze("《版本历史》中的库存", anchors=hints).intent == "lookup"
    assert analyze("《版本历史》中的库存", anchors=hints).must == ("版本历史",)
    assert analyze("pine coast 退款", anchors=hints).must == ("pine coast",)
    assert analyze("Horizon-Lite 导出", anchors=hints).must == ("Horizon-Lite",)
    assert analyze("API-3.5 v1.2", anchors=("API", "v1")).must == ("API-3.5", "v1.2")
    assert analyze("RAG-Pro 2.0").must == ("RAG-Pro", "2.0")
    assert analyze("查秋叶项目的库存").must == ("秋叶",)
    assert analyze("库存", anchors=hints) == analyze("库存")


@pytest.mark.parametrize("query", ["它呢？", "前者怎么做？", "这两种有何区别？", "这份报告说了什么？"])
def test_no_borrowing_subjects_from_hints(query):
    plan = analyze(query, anchors=("一号", "二号"))
    assert plan.clarify and not plan.must and not plan.groups


@pytest.mark.parametrize(
    "query", ["它的费用多少？", "这份报告的留存率", "现在能否离线下载？", "以前的文件"]
)
def test_concrete_topics_can_be_searched_without_an_extra_question(query):
    plan = analyze(query)
    assert plan.groups and not plan.clarify


def test_units_and_versions_are_single_literal_requirements_in_the_original_case():
    query = "Meadow-2.1 v1.10-rc.2+5 在 −2 °C 时，峰值 8.25 mW、传输 9 Mb/s、缓存 16 MB"
    plan = analyze(query)
    assert plan.must == ("Meadow-2.1", "v1.10-rc.2+5", "−2 °C", "8.25 mW", "9 Mb/s", "16 MB")
    assert analyze("8 MW、8 mW、8 mW").must == ("8 MW", "8 mW")
    assert analyze("P95 12.5ms, 90%, 2026-08-15").must == ("P95", "12.5ms", "90%", "2026-08-15")


@pytest.mark.parametrize(
    ("query", "yes", "no"),
    [
        ("v1.3", "发布 v1.3。", "发布 v1.30、v1.3.9 和 v1.3-rc1。"),
        ("16 MB", "文件 16MB", "文件 16 Mb，另一份 116 MB"),
        ("8mW", "功率 8 mW", "峰值 8 MW"),
        ("1.2 Gb/s", "速率 1.2Gb/s", "设备 1.2 GB/s"),
        ("−2 °C", "温度 -2°C", "温度 2°C"),
    ],
)
def test_literals_constrain_semantic_matches(query, yes, no):
    check = matcher(analyze(f"查看 {query} 的费用"))
    assert check(title="价格", body=yes)
    assert not check(title="价格", body=no)


@pytest.mark.parametrize(
    ("assertion", "opposite"),
    [
        ("支持下载", "不支持下载"),
        ("不能下载", "能下载"),
        ("未开放", "已开放"),
        ("已支持离线", "尚未支持离线"),
        ("下载不受支持", "下载受支持"),
        ("不支持下载", "不支持导入，但支持下载"),
        ("不重复上传", "不去重"),
        ("导不出来", "导出成功，上传失败"),
        ("审核通过", "审核失败"),
        ("未确认", "未登录，审核已确认"),
    ],
)
def test_keep_asserted_polarity_bound_to_its_object(assertion, opposite):
    plan = analyze(assertion)
    assert plan.groups[0][0] == assertion
    check = matcher(plan)
    assert check(title="", body=assertion)
    assert not check(title="", body=opposite)


@pytest.mark.parametrize(
    "query", ["支持下载吗？", "下载受支持吗？", "能否支持下载", "能不能下载？", "支不支持下载"]
)
def test_open_question_does_not_assume_polarity(query):
    check = matcher(analyze(query))
    assert check(title="", body="支持下载")
    assert check(title="", body="不支持下载")
    assert not check(title="", body="支持上传")


def test_keyword_filters_survive_parsing_and_outline_only_has_a_subject():
    check = matcher(analyze("共有词 实测"))
    assert check(title="访谈提纲", body="共有词，实测尚未完成")
    assert not check(title="共有词", body="待定")
    assert not check(title="个人实测", body="共有资料包含词语。")
    assert not matcher(analyze("提纲"))(title="实测报告", body="本季销量增长")


def test_repetition_and_punctuation_do_not_create_vacuous_terms():
    for query in ("", "   ", "！？", " \tRAG... ", "说" * 139 + "月", "1." * 70):
        plan = analyze(query)
        assert plan.query == query
        assert all(group and all(word.strip() for word in group) for group in plan.groups)
        assert all(term.strip() and term in query for term in plan.must)


@pytest.mark.parametrize(
    ("question", "yes", "no"),
    [
        ("断了线能接着传文件吗", "文件支持断点续传", "全量上传文件"),
        ("怎么把相同的资料合并", "自动去重", "文件合并"),
        ("关闭读取权限后还能查到吗", "撤权后无法检索", "可以授权访问和检索"),
        ("怎样恢复之前的设置", "配置回滚", "创建新设置"),
        ("更正后批注跳回何处", "引用定位", "更正流程"),
        ("改期后截止时间呢", "更改日期", "仅公布预算"),
        ("每秒能处理几个请求", "吞吐率", "请求延时"),
        ("启动快不快", "启动耗时", "启动流程"),
        ("接口延迟", "API 响应时间", "接口带宽"),
        ("同时能承载多少用户", "并发人数", "日活跃用户"),
        ("运行起来占多少内存", "RAM 使用量", "内存以外仅测磁盘"),
        ("费电吗", "功耗", "电费"),
        ("手机怎么重试", "移动端再试一次", "电脑端再试一次"),
        ("申请退费", "退款申请", "申请退货"),
        ("预约能改时间吗", "预约改期", "预约费用"),
        ("新用户第二天会再来吗", "新客次日留存", "新客订单"),
        ("点击比例是多少", "CTR", "DAU"),
        ("产品需求文档怎么写", "PRD 范本", "访谈提纲"),
        ("把几位发言人的录音分轨", "说话人分离", "合并录音"),
        ("怎么把文字从图片中提取出来", "图像 OCR", "压缩图像"),
    ],
)
def test_colloquial_topics_are_independent_of_the_project(question, yes, no):
    for name in ("松原", "青圃"):
        check = matcher(analyze(name + question))
        assert check(title=name, body=yes)
        assert not check(title=name, body=no)
        assert not check(title="旁支", body=yes)


@pytest.mark.parametrize(
    "literal",
    [
        "2 个月",
        "1个小时",
        "4 个星期",
        "3 个工作日",
        "10自然日",
        "30 个人",
        "2,000 名用户",
        "80个用户",
        "230 台",
        "15次",
        "25 份",
        "1,234.50 万元",
        "1.25e-3 mW",
        "−3.5E+4 MW",
        "3.5‰",
    ],
)
def test_quantity_is_one_original_constraint(literal):
    plan = analyze(f"请查一下 {literal} 的实测结果")
    assert plan.must == (literal,)
    assert not plan.groups


@pytest.mark.parametrize(
    "query, yes, no",
    [
        ("烘干机开一个小时用几度电？", "烘干机每小时耗电量为半度", "烘干机每小时实测功率 500 W"),
        ("待机两小时耗多少电", "待机两个小时用电量", "待机每小时用电量"),
        ("待机一小时耗电多少", "待机每小时用电量 80 Wh", "待机一小时耗电功率为 80 W"),
        ("一个小时的电费", "每小时电费", "每小时耗电量"),
        ("额定功率是多少", "额定功率 700 W", "额定耗电量为 1 度电"),
        ("什么时候能看到第一个字", "首字延迟 210 ms", "即时响应时延 210 ms"),
        ("多久才吐出第一个 token", "TTFT 为半秒", "上下文支持一千个 token"),
        ("首字要多久才出来", "首字时延实测 120 ms", "首字标题排版"),
        ("首字延迟几毫秒", "TTFT 120 ms", "即时消息延迟 120 ms"),
        ("即时消息延迟", "即时消息的时延", "首字时延"),
        ("怎么把相片上的文字复制出来", "图像 OCR", "语音转文字"),
        ("从手机相片里复制出来的文字", "移动端图像文字识别", "电脑端图片文字识别"),
        ("截图里的字能不能提取出来", "截图 OCR", "照片文字识别"),
        ("提取照片里的手写文字", "手写图片 OCR", "图片 OCR 仅支持印刷体"),
        ("多个用户同时访问会卡吗", "并发时响应变慢", "并发人数上限"),
        ("多人同时登录会卡吗", "登录并发时响应延迟增加", "下载并发时响应延迟增加"),
        ("三十人同时使用会卡吗", "三十人并发时有卡顿", "五人并发时有卡顿"),
        ("连着俩月没有续订会怎样", "连续两个月未续费", "连续两个月已续费"),
        ("连续三个月没续费", "连续三个月没有续费", "连续三个月订阅到期"),
        ("已续订两个月", "已续费两个月", "未续费两个月"),
        ("下单后几天能签收", "提交订单后两天内送达", "发货后两天内送达"),
        ("买家下单后要等多久才能收货", "顾客下单后收货耗时一天", "顾客下单后收货再付 20 元"),
        ("收货需要多少钱", "收货费用 20 元", "收货时间为次日"),
        ("怎么还原原先的数据库", "数据库版本回退", "配置回滚"),
        ("恢复旧版索引", "索引回滚", "仅提到切回上一版"),
        ("用印条件", "用印条件", "印刷与印条件"),
        ("雾格阀开一小时用多少电", "雾格阀每小时耗电量", "雾格每小时耗电量"),
    ],
)
def test_time_action_and_object_do_not_disappear(query, yes, no):
    check = matcher(analyze(query))
    assert check(title="", body=yes)
    assert not check(title="", body=no)


@pytest.mark.parametrize(
    "positive, negative",
    [
        ("需要联网", "不再需要联网"),
        ("可以导出", "不可以导出"),
        ("必须登录", "不是必须登录"),
        ("能够上传", "不能够上传"),
    ],
)
def test_assertion_is_a_unit_and_a_question_is_open(positive, negative):
    plan = analyze("星桥 " + positive)
    assert any(group[0] == positive for group in plan.groups)
    assert matcher(plan)(title="星桥", body=positive)
    assert not matcher(plan)(title="星桥", body=negative)
    check = matcher(analyze(f"星桥{positive}吗？"))
    assert check(title="星桥", body=positive)
    assert check(title="星桥", body=negative)
    assert not check(title="另一项目", body=positive)


def test_necessity_question_preserves_subject_and_accepts_both_answers():
    for query in ("需不需要联网", "是否需要联网", "需要联网吗？"):
        plan = analyze(query)
        assert plan.intent == "fact"
        check = matcher(plan)
        assert check(title="", body="需要联网")
        assert check(title="", body="无需联网")
        assert not check(title="", body="需要登录")
    assert matcher(analyze("下载需要什么权限"))(title="下载", body="权限")
    assert not matcher(analyze("不需要联网"))(title="", body="必须联网")


@pytest.mark.parametrize("verb", ("续费", "续订", "续期"))
def test_renewal_polarity_and_period(verb):
    yes = f"{verb}两个月"
    no = f"未{verb}两个月"
    for query, opposite in [(yes, no), (no, yes)]:
        check = matcher(analyze(query))
        assert check(title="", body=query)
        assert not check(title="", body=opposite)
    for question in (f"是否{verb}", f"{verb}了吗？", f"续没{verb}", f"是否已{verb}"):
        check = matcher(analyze(question))
        assert check(title="", body=yes)
        assert check(title="", body=no)
        assert not check(title="", body="订阅到期")
    check = matcher(analyze(f"连续三个月没{verb}"))
    assert check(title="", body="连续三个月没有续费")
    assert not check(title="", body="连续三个月已续费")
    assert not check(title="", body="连续十三个月没有续费")


@pytest.mark.parametrize(
    "question",
    [
        "是免费的吗？",
        "是不是免费的",
        "是否收费？",
        "会不会收费",
        "收不收费",
        "收费么",
        "是否付费",
        "需要付费吗？",
        "是否还需要付费",
        "需不需要付费",
        "付不付费",
        "免费还是收费",
        "是付费的还是免费的？",
        "不免费吗？",
    ],
)
def test_fee_questions_accept_either_answer_for_the_same_subject(question):
    for anchors in ((), ("松岩",)):
        plan = analyze("松岩" + question, anchors=anchors)
        assert plan.intent == "fact"
        assert (
            sum({"免费", "不免费", "收费", "不收费", "付费", "不付费"} <= set(g) for g in plan.groups)
            == 1
        )
        check = matcher(plan)
        for answer in (
            "免费",
            "不免费",
            "收费",
            "不收费",
            "没有收费",
            "不需要收费",
            "需要付费",
            "无需付费",
            "不必付费",
            "无须付费",
        ):
            assert check(title="", body=f"松岩{answer}。")
            assert not check(title="", body=f"山柏{answer}。")
        assert not check(title="松岩", body="到账时间 2 天")


@pytest.mark.parametrize(
    "query, yes, no",
    [
        ("松岩 免费", "免费", "不免费"),
        ("松岩 免费", "免费", "非免费"),
        ("松岩 不免费", "不免费", "免费"),
        ("松岩不是免费的", "不是免费", "免费"),
        ("松岩 收费", "收费", "不收费"),
        ("松岩 不收费", "免费", "收费"),
        ("松岩 付费", "付费", "不付费"),
        ("松岩 付费", "付费", "无需付费"),
        ("松岩 不付费", "不付费", "付费"),
        ("只找松岩收费的", "收费", "免费"),
        ("为什么松岩收费？", "收费", "不收费"),
        ("哪款松岩免费？", "免费", "收费"),
        ("松岩需要付费", "需要付费", "不需要付费"),
        ("松岩不需要付费", "不需要付费", "需要付费"),
        ("松岩怎么付费？", "扫码付费", "免费"),
        ("松岩何时免费？", "明年免费", "明年收费"),
        ("松岩付费后能导出吗？", "付费可导出", "免费可导出"),
        ("松岩是否支持付费？", "支持付费", "免费"),
        ("松岩免费版能导出吗？", "免费版支持导出", "付费版支持导出"),
        ("松岩付费用户有多少", "付费用户有十人", "免费用户有十人"),
        ("松岩是否免费试用", "可以免费试用", "正式版收费"),
        ("松岩离线下载是否收费", "离线下载不收费", "离线上传收费"),
    ],
)
def test_fee_filters_and_other_subjects_do_not_become_open_questions(query, yes, no):
    check = matcher(analyze(query))
    assert check(title="松岩", body=yes)
    assert not check(title="松岩", body=no)


@pytest.mark.parametrize("term", ["付费", "不付费", "需要付费", "无需付费", "不再免费", "不再收费"])
def test_explicit_fee_predicates_remain_intact(term):
    assert analyze("松岩 " + term).groups == (("松岩",), (term,))


@pytest.mark.parametrize(
    "question", ["多少钱？", "价格是多少", "收费多少元？", "的收费是多少？", "怎么收费？"]
)
def test_status_alone_is_not_an_amount(question):
    check = matcher(analyze("松岩" + question))
    assert check(title="松岩", body="价格为 19.9 元")
    for status in ("收费", "不收费", "免费", "需要付费", "收费版支持 10 人"):
        assert not check(title="松岩", body=status)


def test_fee_query_preserves_literal_amount_and_billing_period():
    plan = analyze("松岩 每月收费 19.9 元")
    assert plan.must == ("19.9 元",)
    check = matcher(plan)
    assert check(title="松岩", body="按月收费 19.9 元")
    assert not check(title="松岩", body="每年收费 19.9 元")
    assert not check(title="松岩", body="每月收费 199 元")
    assert not check(title="松岩", body="每月不收费，另购配件 19.9 元")


@pytest.mark.parametrize(
    "query",
    [
        "澄风机 双方 噪声 实测",
        "澄风机 两方 噪声 实测",
        "澄风机甲乙双方实测噪声分别是多少？",
        "双方对澄风机的噪声实测结果如何？",
        "澄风机的噪声双方各测得多少？",
        "两方各自实测澄风机噪声是多少？",
        "澄风机双方的噪声测量结果",
        "澄风机两方测得的噪声分别是多少？",
        "澄风机的噪声双方各是多少？",
        "澄风机 实验室甲与实验室乙 噪声 实测",
        "澄风机 甲实验室、乙实验室 噪声 实测",
        "澄风机 甲乙两家实验室 噪声 实测",
        "澄风机 两家 噪声 实测",
        "澄风机两方的噪声读数各是多少？",
        "澄风机双方的噪声实测值是多少？",
        "澄风机两方的噪声测量值分别为多少？",
        "两方独立实测的澄风机噪声各是多少？",
        "澄风机双方测出来的噪声有多大？",
        "澄风机双方测出的噪声是多少？",
        "澄风机多方实测噪声各是多少？",
    ],
)
def test_each_measurement_can_match_without_naming_the_other_party(query):
    plan = analyze(query)
    assert plan.query == query and plan.groups and not plan.clarify
    check = matcher(plan)
    for speaker in ("实验室甲", "乙实验室"):
        assert check(title="", body=f"{speaker}测得澄风机噪声为 26 分贝。")
        assert not check(title="", body=f"{speaker}测得澄风机风速为 4 米每秒。")
        assert not check(title="", body=f"{speaker}测得映河机噪声为 22 分贝。")


def test_selected_measurement_speakers_are_not_wildcards():
    check = matcher(analyze("林鹤仪 甲方和乙方 温度 实测"))
    for who in ("甲方", "乙方"):
        assert check(title="", body=f"林鹤仪温度实测，{who}测得 25 ℃。")
    assert not check(title="", body="林鹤仪温度实测，丙方测得 25 ℃。")
    lab = matcher(analyze("林鹤仪 甲实验室和乙实验室 温度 实测"))
    assert not lab(title="", body="林鹤仪温度实测，丙实验室测得 25 ℃。")
    assert not lab(title="", body="林鹤仪温度实测，甲公司测得 25 ℃。")
    single = matcher(analyze("林鹤仪 甲实验室 温度 实测"))
    assert single(title="", body="林鹤仪温度实测，实验室甲测得 25 ℃。")
    assert not single(title="", body="林鹤仪温度实测，实验室乙测得 25 ℃。")


def test_measurement_scope_does_not_replace_a_named_object_or_limit():
    query = "《榆湾》 GW-8 v1.20 北侧 双方 5 mW 功率 实测"
    plan = analyze(query)
    assert plan.query == query and plan.must == ("榆湾", "GW-8", "v1.20", "5 mW")
    check = matcher(plan)
    original = "榆湾 GW-8 v1.20 北侧功率实测，实验室甲测得 5 mW。"
    assert check(title="", body=original)
    for term, other in [
        ("榆湾", "北湾"),
        ("GW-8", "GW-80"),
        ("v1.20", "v1.2"),
        ("北侧", "南侧"),
        ("5 mW", "5 MW"),
    ]:
        assert not check(title="", body=original.replace(term, other))
    assert analyze("《双方》 噪声 实测").must == ("双方",)
    assert analyze("两方研究院 噪声 实测", anchors=("两方研究院",)).must == ("两方研究院",)


@pytest.mark.parametrize(
    "query",
    [
        "双方合同签署条件",
        "双方合同中的实测条款",
        "两方的测试结果如何写进协议",
        "双方 噪声 实测 提纲",
        "两方实测访谈问卷",
        "双方实测",
        "双方的实测结果是多少？",
        "双方测试结果",
        "双方的实测值是多少？",
        "双方测试报告模板",
        "双方实测交付计划",
        "双方实测的第三方合同",
        "实测这两方面的区别",
        "双方共同实测功率",
        "交付给双方的实测结果",
        "向两方发送实测报告",
    ],
)
def test_non_measurement_uses_and_missing_subject_do_not_lose_the_parties(query):
    label = "双方" if "双方" in query else "两方"
    plan = analyze(query)
    assert any(label in group[0] for group in plan.groups)
    if "问卷" in query or "提纲" in query:
        assert plan.intent == "outline"


def test_measurement_scope_keeps_the_direction_and_negation():
    for query in ("甲方向乙方发送货物，双方实测运费", "甲乙双方共同向西岸寄送的实测时效"):
        assert any("双方" in group[0] for group in analyze(query).groups)
    q = "雁岭站 东向西 双方 噪声 实测"
    check = matcher(analyze(q))
    assert check(title="", body="雁岭站东向西噪声实测，甲方测得 22 分贝。")
    assert not check(title="", body="雁岭站西向东噪声实测，甲方测得 22 分贝。")
    limited = matcher(analyze("云杉 双方 实测 不支持离线下载"))
    assert not limited(title="", body="云杉实测，甲方支持离线下载。")
