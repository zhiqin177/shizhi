"""Guard explicit pairs of participants inside a candidate quote.

Extract role pairs from the same predicate, never from the order of two
substrings in a paragraph. A question without a pair adds no restriction.
"""

import re

# Each row describes a transfer. In the second column the grammatical subject
# is the recipient (the buyer receives the goods, the seller provides them).
_TRANSFERS = (
    (("销售", "出售", "卖出", "卖", "供货"), ("采购", "购买", "购入", "买入", "买")),
    (("支付", "付款", "付", "汇款", "打款", "转账", "汇出"), ("收款",)),
    (("交付", "交接", "移交", "交", "转交", "递交", "提交"), ("接收",)),
    (("授权", "授予"), ()),
    (("借出", "出借"), ("借入", "借用", "借")),
    (("邮寄", "寄送", "发送", "寄出", "发出", "递送", "发运", "寄来", "发来", "寄了", "发了"), ()),
    (("捐赠", "捐", "赠送", "转赠"), ()),
)
_ACTION = {
    word: (forward[0], reverse)
    for forward, backward in _TRANSFERS
    for reverse, words in ((False, forward), (True, backward))
    for word in words
}
_VERB = "|".join(sorted(_ACTION, key=len, reverse=True))
_NAME = r"[\u3400-\u9fffA-Za-z0-9·_-]"
# “甲向乙付款”、“乙被甲授权”、“乙收到甲支付的货款”。
_PAIR = re.compile(
    rf"(从|向|给|被|收到了?|获得了?|获|接受了?)({_NAME}{{1,20}}?)(?:那里|处|的)?({_VERB})"
)
# “货款由甲支付给乙”、“从甲发往乙”。
_TO = re.compile(
    rf"(?:(?P<verb>{_VERB})给了?|(?P<grant>授权)(?={_NAME}{{1,20}}(?:使用|访问|办理))|"
    rf"(?P<mail>(?:邮寄|寄送|发送|递送|发运|[发寄送])(?:给了?|至|到)|寄往)|"
    rf"[发开运驶送飞]往|运[至到])(?P<to>{_NAME}+)"
)
_BREAK = re.compile(r"[，,。！？；：!?;:\n]|另外|同时|并且|而是")
_INTRO = re.compile(
    r"^(?>麻烦|劳烦|请问|请|帮我|帮忙|我想|想|能否|可否|能不能|能|可以|一下|"
    r"看下|看看|查查|查下|查询|查|找找|找下|核对下?|确认下?|问问?|了解|知道|告诉我|如何|怎么)+"
)
_BEFORE = re.compile(
    r"(?>怎么|如何|究竟|到底|已经|曾经|没有|并未|未|不|是否|还要|需要?|应该|可以|"
    r"正在|准备|何时|什么时候|一共|共|又|已|要|能|将|曾|才|再|的)+$"
)
_AFTER = re.compile(
    r"的|何时|什么时候|多久|多少|哪些|什么|几点|使用|访问|办理|预计|需要|"
    r"每[天日件吨]|最[早晚]|早上|上午|下午|晚上|共计|一共|[吗呢了约共在于为]"
)
_UNKNOWN = re.compile(
    r"谁|哪|何处|什么|^(?:[我你他她它]们?|[这那]?[趟班辆艘]?(?:列车|车|货轮|货船|航班)|"
    r"去年|今年|今天|昨天|最近)$"
)


# Time on a shipment is not part of its destination. Match a complete
# trailing expression, not a character such as 于, 在, 的 or 要 inside a name.
_VALUE = r"(?:\d+(?:\.\d+)?|[零〇一二两三四五六七八九十百半]+|几|多少)"
_DURATION = rf"(?:多久|多长时间|{_VALUE}个?(?:工作日|自然日|小时|分钟|天|日|周|月))"
_DATE = (
    rf"(?:何时|什么时候|哪一?[天日]|(?:周|星期|礼拜)[一二三四五六日天几]|"
    rf"(?:{_VALUE}年)?(?:{_VALUE}月)?{_VALUE}[日号]|{_VALUE}点(?:半|{_VALUE}分)?|今天|明天|昨天)"
)
_POST_TAIL = re.compile(
    rf"(?:的?(?:时间|日期|时长)?(?:一般|通常|计划(?=(?:在|于)?{_DATE})|预计|大约|大概|大致|约)?"
    rf"(?:是|为)?(?:要|需要?|耗时|用时|在|于|约)?(?:早上|上午|下午|晚上)?(?:{_DURATION}|{_DATE})"
    r"(?:(?:就|才)?(?:能|可以)?(?:送达|到达|到货|收到|签收|寄出|发出|到))?[吗呢了]?|[吗呢])$"
)
_SEND_DATE = re.compile(rf"(?:计划[于在]?|预计[于在]?|将于|在|于){_DATE}$")
_POSTAL = "邮寄"
_CARGO = re.compile(
    r"(?:[这那]一?[个件封批份箱张本])?(?:包裹|快递|样品|样册|邮件|信件|快件|文件|材料|资料|图纸|货物|货件|邮包|货轮|列车)"
)
_ROUTE_FROM = re.compile(rf"^(?:从|\w*?{_CARGO.pattern}(?:由|从|自|被))")


def _postal_sender(before: str, quoted: tuple[str, ...]) -> str:
    # Only strip a route marker at the start or following explicit cargo.
    # Splitting at every 自 or 由 can turn different senders into the same one.
    name = _ROUTE_FROM.sub("", before)
    if name in quoted:
        return name
    name = _SEND_DATE.sub("", name)
    if name in quoted:
        return name
    source = _BEFORE.sub("", name).removesuffix("计划").removesuffix("预计")
    return "" if _CARGO.fullmatch(source) else source


def _links(text: str):
    quoted = tuple(re.findall(r"[“《]([^”》]+)[”》]", text))
    for part in _BREAK.split(re.sub(r"[ \t“”《》]+", "", text)):
        clause = _INTRO.sub("", part)
        for m in _PAIR.finditer(clause):
            preposition, other, verb = m.groups()
            action, receives = _ACTION[verb]
            if action == _POSTAL:
                subject = _postal_sender(re.split("把|将", clause[: m.start()], maxsplit=1)[0], quoted)
                # 处 may belong to the office name, not a locative particle.
                other = clause[m.start(2) : m.start(3)].removesuffix("的")
            else:
                subject = _BEFORE.sub("", clause[: m.start()].rsplit("由", 1)[-1])
                subject = re.split("把|将", subject, maxsplit=1)[0]
                other = _BEFORE.sub("", other)
            # In “货物被甲交付给乙”, 被 introduces the sender of the
            # following 给 construction. The goods are not the recipient.
            if clause.startswith("给", m.end()) or (preposition == "从" and not receives):
                continue
            # “向乙采购” and “乙获得甲授权” both reverse the surface order.
            reverse = receives if preposition in ("从", "向", "给") else not receives
            if reverse:
                yield action, other, subject
            else:
                yield action, subject, other
        for m in _TO.finditer(clause):
            before = re.split("把|将", clause[: m.start()], maxsplit=1)[0]
            # A trailing 给 makes the left party the sender, even for 借给.
            action = (
                _ACTION[m["verb"]][0] if m["verb"] else m["grant"] or (_POSTAL if m["mail"] else "发往")
            )
            if action == _POSTAL:
                source = _postal_sender(before, quoted)
                target = m["to"] if m["to"] in quoted else _POST_TAIL.sub("", m["to"])
            else:
                source = _BEFORE.sub("", re.split("从|由|自|被", before)[-1])
                target = _AFTER.split(m["to"], 1)[0]
                if action == "发往" and (tail := _POST_TAIL.search(m["to"])):
                    target = m["to"][: tail.start()]
            # Keep the existing route equivalence of 寄往 and 发往.
            yield "发往" if m["mail"] == "寄往" else action, source, target


def fits(query: str, sentence: str) -> bool:
    """Require a local same-direction reading only for two explicit roles."""
    needed = {
        (action, src, dst)
        for action, src, dst in _links(query)
        if src != dst and all(p and not _UNKNOWN.search(p) for p in (src, dst))
    }
    if not needed:
        return True
    seen = set(_links(sentence))
    # A recipient followed immediately by the goods (“借给甲相机”) has
    # no delimiter. Only split off an object explicit in the count question.
    goods = re.search(r"(?:几|多少)[台件份部本箱张套批辆个]([\u3400-\u9fff]{2,8})[？?]?$", query)
    return all(goods and (action, src, dst + goods[1]) in seen for action, src, dst in needed - seen)
