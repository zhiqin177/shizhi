"""Fictitious transfers. Names and verb order alone are not enough."""

import pytest

from app.services.retrieval_direction import fits


@pytest.mark.parametrize(
    "question,same,wrong",
    [
        (
            "能帮我查一下松园从雨桥采购的陶土单价吗？",
            ("松园向雨桥购买了陶土。", "陶土由松园从雨桥采购。", "雨桥把陶土卖给松园。"),
            ("雨桥从松园采购了陶土。", "松园从南桥采购陶土，雨桥从柳塘采购陶土。"),
        ),
        (
            "南梧向西塔交付的工件有几件？",
            (
                "西塔收到南梧交付的工件。",
                "工件由南梧交付给西塔。",
                "南梧将工件移交给西塔。",
                "工件被南梧交付给西塔。",
            ),
            (
                "南梧收到西塔交付的工件。",
                "工件由西塔交付给南梧。",
                "工件被西塔交付给南梧。",
                "南梧向西塔支付货款，南梧向虹园交付工件。",
            ),
        ),
        (
            "请问竹轩向渔湾支付了多少钱？",
            ("渔湾收到竹轩支付的 500 元。", "竹轩给渔湾付款了。", "货款由竹轩支付给渔湾。"),
            (
                "渔湾向竹轩支付了五十元。",
                "竹轩收到渔湾支付的 500 元。",
                "竹轩向江海支付了50元。山里向渔湾支付了40元。",
            ),
        ),
        (
            "请问星轮将版权授权给春木的期限是多久？",
            (
                "春木被星轮授权使用版权。",
                "星轮向春木授权三年。",
                "星轮授权春木使用三年。",
                "版权由星轮授权给春木。",
                "春木获得了星轮的授权。",
            ),
            ("星轮被春木授权。", "春木把版权授权给星轮。", "春木获得了云朵的授权，星轮向红云授权。"),
        ),
        (
            "东港被西渡授权了吗？",
            ("西渡授权给东港。", "东港获得西渡授权。"),
            ("东港向西渡授权。", "西渡被东港授权。"),
        ),
        (
            "麻烦看看从南川港发往北星港的货轮几点开船？",
            (
                "货轮从南川港开往北星港。",
                "南川港发往北星港每天一班。",
                "南川港发往北星港的货轮正午开船。",
            ),
            (
                "北星港发往南川港的货轮正午开船。",
                "南川港发往星港的货轮八点开船，东港发往北星港的十点开船。",
            ),
        ),
        (
            "甲向乙交付了几份？",
            ("乙收到甲交付的材料。", "文件由甲转交给乙。"),
            ("甲向丙交付，丁向乙交付。", "乙向甲交付了六份。", "甲向乙\n丙交付给丁。"),
        ),
        (
            "月阁把钱付给了南湖吗？",
            ("月阁向南湖支付了货款。", "货款由月阁付给了南湖。"),
            ("南湖向月阁支付了货款。", "月阁收到了南湖支付的货款。"),
        ),
        (
            "青枝向风塔借了几部相机？",
            ("风塔借给青枝相机。", "相机由风塔借给青枝。"),
            ("青枝借给风塔相机。", "风塔借给青枝分社相机。"),
        ),
        (
            "甲向乙借的设备什么时候归还？",
            ("乙把设备借给甲。", "甲从乙借入了设备。"),
            ("甲向乙出借了设备。", "甲把设备借给乙。"),
        ),
    ],
)
def test_both_roles_must_belong_to_the_same_transfer(question, same, wrong):
    for sentence in same:
        assert fits(question, sentence), sentence
    for sentence in wrong:
        assert not fits(question, sentence), sentence


@pytest.mark.parametrize(
    "question",
    [
        "我想知道石榴站的车什么时候到？",
        "请问从青林站发往哪里？",
        "发往雪松港的货轮几点到？",
        "这班车发往雪松港吗？",
        "能帮我看看从绿洲采购的是什么？",
        "请问我怎么给青果授权？",
        "甲向谁支付租金？",
        "怎么把只读权限授权给访客？",
        "看看交付记录的提纲",
    ],
)
def test_no_extra_constraint_without_two_named_parties(question):
    assert fits(question, "其他校验负责主题与答案。")


@pytest.mark.parametrize(
    "question,same,opposite",
    [
        ("枫仓寄到沐桥要多久？", "枫仓寄到沐桥通常要 2 天。", "沐桥寄到枫仓通常要 4 天。"),
        (
            "栗林把样册发给岚港是星期几？",
            "栗林把样册发给岚港是在星期二。",
            "岚港把样册发给栗林是在星期四。",
        ),
        (
            "画册从素岭邮寄到桐湾需要几天？",
            "画册从素岭寄至桐湾一般需要三天。",
            "画册从桐湾寄到素岭需要四天。",
        ),
        ("包裹从山谷寄往冷泉一般要多久？", "山谷寄往冷泉要两天。", "冷泉寄往山谷需要 2 天。"),
        ("叶原寄到青荫要几小时？", "叶原寄到青荫大约需要 6 小时。", "青荫寄到叶原通常要 9 小时。"),
        (
            "样品由河谷实验室寄给北塔中心要几个工作日？",
            "河谷实验室把样品寄给北塔中心预计需要 2 个工作日。",
            "北塔中心把样品寄给河谷实验室要三个工作日。",
        ),
        (
            "雾港将清单发送给林湾是哪天？",
            "雾港将清单发送给林湾是周一。",
            "林湾将清单发送给雾港是周四。",
        ),
        (
            "棋社把邀请函发给书院是几月几日？",
            "棋社把邀请函发给书院是在 3 月 6 日。",
            "书院把邀请函发给棋社是在 3 月 6 日。",
        ),
        (
            "邮包从青塔寄到雨津通常要多长时间？",
            "青塔寄到雨津耗时 36 小时。",
            "雨津寄到青塔耗时 36 小时。",
        ),
        (
            "山岚把计划书寄给木桥是哪一天？",
            "山岚把计划书寄给木桥是在周三。",
            "木桥把计划书寄给山岚是在周五。",
        ),
        (
            "蓝桨计划把发票发给暮川是星期几？",
            "蓝桨把发票发给暮川计划在星期三。",
            "暮川把发票发给蓝桨计划在星期三。",
        ),
        (
            "东桥到货组计划寄往梨洲需要多久？",
            "东桥到货组寄往梨洲要五天。",
            "梨洲寄往东桥到货组要五天。",
        ),
        (
            "羽舟什么时候向陶坊发送确认函？",
            "羽舟把确认函发给陶坊是在星期二。",
            "陶坊向羽舟发送了确认函。",
        ),
        (
            "拾星社向晴湖馆邮寄展签要多久？",
            "晴湖馆收到拾星社邮寄的展签。",
            "拾星社收到晴湖馆邮寄的展签。",
        ),
    ],
)
def test_mail_endpoints_are_separate_from_date_duration_and_cargo(question, same, opposite):
    assert fits(question, same)
    assert not fits(question, opposite)


@pytest.mark.parametrize(
    "name",
    [
        "青港计划院",
        "春风要塞",
        "长河在水站",
        "于桥",
        "美的工坊",
        "北海需要站",
        "朝阳通常站",
        "晨岛计划中心",
        "雨港星期三工作室",
    ],
)
def test_temporal_words_inside_a_destination_are_not_delimiters(name):
    q = f"东田寄到{name}要多久？"
    assert fits(q, f"东田寄到{name}通常要两天。")
    assert not fits(q, f"东田寄到{name}分站通常要两天。")
    assert not fits(q, f"东田寄到{name[:-1]}要多久？")


@pytest.mark.parametrize(
    "q,wrong",
    [
        ("岭川把校样发给竹圃是星期几？", "竹圃把校样发给岭川是星期五。"),
        ("洛台发送给橙山是哪天？", "洛台发送给白泽，白泽发送给橙山。"),
        ("槐桥寄到麦坞要多久？", "寄到麦坞通常要两天。"),
        ("槐桥寄到麦坞要多久？", "槐桥寄到麦坞东区要三天。"),
        ("沐港寄到岭海要多久？", "沐港向岭海付款两天后到账。"),
        ("沐港寄到岭海要多久？", "沐港寄到南林。北山寄到岭海。"),
        ("橡树发送给临水规划院是星期几？", "橡树发送给临水规划院西楼是星期几？"),
        ("茉莉把计划发给于河是周几？", "茉莉把计划发给于海是周几？"),
    ],
)
def test_reversed_split_missing_or_partial_participants_do_not_witness_a_pair(q, wrong):
    assert not fits(q, wrong)


@pytest.mark.parametrize(
    "q",
    [
        "寄到青塘要多久？",
        "谁寄到青塘要两天？",
        "发给云岭是哪天？",
        "把计划发给苗圃是星期几？",
        "请问我向蓝湖发送的订单是哪天的？",
        "黄平寄到哪里？",
    ],
)
def test_one_endpoint_is_not_a_pair(q):
    assert fits(q, "此处只检查明确给出的两方。")


@pytest.mark.parametrize(
    "q,same,opposite,requires_result",
    [
        ("枫仓寄到沐桥要多久？", "枫仓寄到沐桥通常要 2 天。", "沐桥寄到枫仓通常要 4 天。", True),
        (
            "栗林把样册发给岚港是星期几？",
            "栗林把样册发给岚港是在星期二。",
            "岚港把样册发给栗林是在星期四。",
            False,
        ),
    ],
)
def test_reverse_mail_is_not_quoted_even_as_a_lead(user, q, same, opposite, requires_result):
    from library_support import call, upload

    def find(**scope):
        return call(user, "library/retrieve", "POST", q=q, **scope)

    other = upload(user, "旁证.txt", opposite)["entry"]
    other_scope = dict(entry_id=other["id"], version=other["version"])
    for r in (find(), find(**other_scope)):
        assert r["status"] != "ok" and not any(hit["quote"] for hit in r["items"])
    doc = upload(user, "原文.txt", same)["entry"]
    scope = dict(entry_id=doc["id"], version=doc["version"])
    for r in (find(), find(**scope), find(**scope, edition_id=doc["versions"][0]["id"])):
        if requires_result:
            assert r["status"] == "ok" and r["items"][0]["kind"] == "result"
        assert [(hit["id"], hit["quote"]) for hit in r["items"] if hit["quote"]] == [(doc["id"], same)]
    assert not any(hit["quote"] for hit in find(**other_scope)["items"])


@pytest.mark.parametrize(
    "sender", ["自由港", "青川自由行社", "自由港计划处", "永安自助站", "凉城自动化组", "由心社"]
)
def test_sender_does_not_lose_parts_of_a_name(sender):
    q = f"从{sender}寄到晴湖一般要几天？"
    assert fits(q, f"{sender}寄到晴湖要 2 天。")
    assert not fits(q, f"云岭{sender}寄到晴湖要 2 天。")
    assert not fits(q, f"晴湖寄到{sender}要 2 天。")


@pytest.mark.parametrize(
    "question,same,wrong",
    [
        (
            "从路桥寄到溪口一般要几天能到？",
            "从路桥寄到溪口通常两天就能到。",
            "路桥寄到溪口北站需要两天。",
        ),
        ("橡木把图纸发给陶园是周几？", "陶园收到了橡木发来的图纸。", "橡木收到了陶园发来的图纸。"),
        ("请问夏湾向红叶寄出了几份稿件？", "红叶收到夏湾寄来的稿件。", "夏湾收到红叶寄来的稿件。"),
        ("罗杉给青平寄了几份？", "罗杉把画稿寄给青平。", "青平把画稿寄给罗杉。"),
        (
            "港区将收据发给茶园是什么时候？",
            "港区把收据发送给茶园计划在周五。",
            "港区把收据发送给茶园计划部是在周五。",
        ),
        ("松月邮寄到云峰需要几天？", "从松月邮寄到云峰约需三天。", "从松月邮寄到云峰街道需三天。"),
    ],
)
def test_new_postal_wording_still_needs_both_complete_endpoints(question, same, wrong):
    assert fits(question, same)
    assert not fits(question, wrong)


@pytest.mark.parametrize(
    "question",
    [
        "这个包裹寄到西原要多久？",
        "样册发给谁来着？",
        "这封邮件发给南湾是星期几？",
        "计划寄往青谷要几天？",
    ],
)
def test_unknown_sender_or_addressee_is_not_invented(question):
    assert fits(question, "不能自行补出参与方。")


@pytest.mark.parametrize(
    "q,yes,no",
    [
        (
            "木湖向南桥办事处发送清单是星期几？",
            "木湖把清单发给南桥办事处是在周五。",
            "木湖向南桥办事发送清单是星期二。",
        ),
        (
            "西云把清单发给审批处是周几？",
            "西云向审批处发送了清单。",
            "西云把清单发给审批处下属机构是周五。",
        ),
        (
            "晴川寄到远方计划部是几号？",
            "晴川寄到远方计划部是在 6 月 8 日。",
            "晴川寄到远方是在 6 月 8 日。",
        ),
        ("请问从木泉寄往柳川要多久？", "木泉寄往柳川预计两天送达。", "木泉寄往柳川北站预计两天送达。"),
        ("从白林邮寄到桥南需要几天？", "白林邮寄到桥南一般三天到达。", "桥南向白林邮寄需要三天。"),
        (
            "石阶寄给山里“银杏计划”要多久？",
            "石阶寄给山里银杏计划通常要三天。",
            "石阶寄给山里银杏通常要三天。",
        ),
    ],
)
def test_role_names_are_not_shortened_at_a_time_word(q, yes, no):
    assert fits(q, yes)
    assert not fits(q, no)


@pytest.mark.parametrize(
    "question,statement,other",
    [
        ("区域仓从花田发往翠池要多久？", "花田发往翠池通常要 2 天。", "翠池发往花田通常要 2 天。"),
        (
            "枣园计划于周三把请柬发给石岗吗？",
            "枣园把请柬发给石岗是在周三。",
            "石岗把请柬发给枣园是在周三。",
        ),
        (
            "青芦向槐树发送的时间是星期几？",
            "青芦在周三向槐树发送了样本。",
            "槐树在周三向青芦发送了样本。",
        ),
        (
            "“浮岛计划”把通知发给石桥是哪天？",
            "“浮岛计划”把通知发给石桥是在周四。",
            "浮岛把通知发给石桥是在周四。",
        ),
        ("从舟港寄到“白塔三号”要几天？", "舟港寄到白塔三号需要三天。", "舟港寄到白塔需要三天。"),
    ],
)
def test_calendar_can_modify_the_predicate_but_not_an_explicit_name(question, statement, other):
    assert fits(question, statement)
    assert not fits(question, other)


def test_travel_and_dispatch_time_must_not_shorten_a_route_or_an_office_name():
    assert fits("从青谷发往纸桥的货轮几点开船？", "青谷发往纸桥下午三点。")
    head = "北岭风光艺术研究院工业材料流通与展览专项管理办公室"
    assert not fits(f"月明发给{head}东组是哪天？", f"月明发给{head}西组是在星期五。")
    assert fits("青桐寄往东坡要几天？", "青桐发往东坡一般要三天。")
