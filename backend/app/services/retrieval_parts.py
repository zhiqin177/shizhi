"""Two independently searchable facts about one explicitly shared subject."""

import re
from dataclasses import dataclass

from app.services.retrieval_intent import analyze
from app.services.retrieval_terms import UNIT_PATTERN
from app.services.retrieval_types import Plan

# A conjunction alone does not make two requests. Require two complete, different
# relations, with no unparsed words left in the second one.
_JOIN = re.compile(
    r"[，,、；;?？]\s*(?:以及|还有|并且|还要|另外|又)?|以及|还有|和|及|(?<!参)与|(?<=上车)(?=到哪)"
)
_UNSAFE = re.compile(
    r"比较|对比|相比|[型版款代]比|差异|区别|相差|合计|一共|总共|关系|否则|如果|假如|是否|还是|或者|"
    r"分别比|谁更|哪[种款]|[不没未否或]|只[问查看]|排除|而非|而是|历史|旧[版稿]|上[一个]版|"
    r"第\s*[一二三四五六七八九十几Nn\d]+\s*版|修改前|修订前|最初|原先|此前|之前"
)
_ASK = re.compile(r"哪|多少|几[天人日个站]|多[久长高大重快远深宽]|何时|什么|如何收费|怎么收费|[?？]")
_DAY = re.compile(r"(?:周|星期|礼拜)[一二三四五六日天]|工作日|节假日|周末")
_WHERE = r"哪(?:儿|里|一?站|个站点?)?"
_AT = rf"(?:分别|各)?(?:是|在)?{_WHERE}"
_DURATION = r"(?:多久|多长时间|(?:几|多少)个?(?P<unit>工作日|天|小时|分钟))"
# Keep boarding, alighting and the terminus distinct. A route origin does not
# establish where a passenger can board.
_RELATIONS = (
    (
        rf"(?:在|从|去|到)?{_WHERE}(?:坐车?|上车|乘车|搭车)|(?:上车|乘车)(?:地点|位置|站点?|点)?(?:{_AT})?",
        ("上车", "乘车点", "上客点"),
    ),
    (rf"(?:在|到)?{_WHERE}下车|下车(?:地点|位置|站点?|点)?(?:{_AT})?", ("下车", "下客点")),
    (
        rf"(?:最后|最终)?(?:坐到|到达|到|开到|停在){_WHERE}|(?:终点站?|终站|最后一站)(?:{_AT})?",
        ("终点", "终到", "终站", "最后一站", "最后到", "最终到"),
    ),
    (rf"(?:从{_WHERE}出发|起点站?(?:{_AT})?)", ("起点", "始发", "出发地")),
    (
        rf"{_DURATION}(?:才|能|可以)?(?:办好|办完|办结)",
        ("办好", "办完", "办结", "办理时限", "办理周期"),
    ),
    (rf"{_DURATION}(?:才|能|可以)?到账", ("到账", "入账")),
    (rf"持续了?{_DURATION}", ("持续", "时长")),
    (rf"{_DURATION}(?:才|能|可以)?(?:送到|送达|到货)", ("送到", "送达", "到货")),
    (r"(?:什么时候|何时|哪天)到期", ("到期", "有效期")),
    (r"(?:什么时候|何时|哪天)截止报名", ("截止报名", "报名截止")),
    (r"(?:什么时候|何时|哪天)截止", ("截止", "截至")),
)
_PATTERNS = tuple((re.compile(f"(?:{expr})$"), words) for expr, words in _RELATIONS)
_LENGTH = ("耗时", "时长", "时间", "时限", "工作日", "天", "小时", "分钟", "日内", "次日", "当天")
_PRICE = re.compile(r"(?:需要|要|得)?(?:花|付|收)?多少钱$|(?:怎么|如何)收费$")
_TIME = re.compile(rf"(?:需要|要|得等|耗时)?{_DURATION}$")
_METRIC = re.compile(
    r"(?P<name>(?:平均|最大|最小|峰值|最低|最高|总)?(?:"
    r"温度|湿度|噪声|噪音|水深|海拔|里程|爬升|距离|长度|宽度|高度|面积|(?:上传|下载|上行|下行)?速度|功率|功耗|耗电量|能耗|电费|油耗|"
    r"首字延迟|延迟|时延|响应时间|吞吐量|准确率|正确率|召回率|查全率|精确率|转化率|成功率|"
    r"费用|价格|票价|租金|运费|报名费|手续费|服务费|月费|年费|时限|期限|办理时限|处理时限|"
    r"截止日期|截止日|截止时间|报名截止日期|报名截止日|报名截止时间|到账时限|"
    r"(?:开始|结束|入场|开场|退场|出发|到达|发车|首班|末班|等待|报名|办理|到账)时间|时长|耗时|用时|"
    r"(?:参与|报名|参赛|完赛|参加|到场|参会|入场)?人数|人次|票数|数量|名额|收入|销售额|成交额|"
    r"(?:整机|机身|水箱|电池|机箱|外壳)(?:的)?(?:重(?:量)?|容量|容积)|重量|容量|容积))"
    r"(?:分别|各自|各)?(?:是|为|要|有|需)?"
    rf"(?:(?:多少|几)\s*(?P<unit>{UNIT_PATTERN}|度)?"
    r"|什么(?:时候)?|何时|哪天|多久|多长(?:时间)?|多大|多高|多重|多快)?$"
)
_COMPONENT = re.compile(r"(整机|机身|水箱|电池|机箱|外壳)的?(重(?:量)?|容量|容积|多重|多大)$")
_PEOPLE = re.compile(
    r"(?:有)?多少人(?P<verb>参加|到场|报名|参会|参赛|完赛|入场)$"
    r"|(?P<event>参加|到场|报名|参会|参赛|完赛|入场)了?多少人$"
)


@dataclass(frozen=True)
class _Target:
    start: int
    groups: tuple[tuple[str, ...], ...]
    unit: str = ""


def _names(name: str) -> tuple[str, ...]:
    # Reuse existing aliases only for a whole metric. E.g. 手续费 must
    # never turn into a search for 续费, or 首字延迟 into general 延迟.
    if m := _COMPONENT.fullmatch(name):
        obj, measure = m.groups()
        values = ("重", "重量") if "重" in measure else ("容量", "容积")
        return tuple(obj + sep + value for sep in ("", "的") for value in values)
    if name.startswith("报名截止"):
        return ("报名截止", "截止报名")
    groups = analyze(name).groups
    if len(groups) == 1 and groups[0][0] == name:
        return groups[0]
    return (name,)


def _target(text: str) -> _Target | None:
    for pattern, words in _PATTERNS:
        if match := pattern.search(text):
            if "unit" not in pattern.groupindex:
                return _Target(match.start(), (words,))
            if match["unit"]:
                return _Target(match.start(), (words,), match["unit"])
            return _Target(match.start(), (words, _LENGTH))
    if match := _PEOPLE.search(text):
        action = match["verb"] or match["event"]
        return _Target(match.start(), ((action,), ("人数", "人次", "人")))
    if match := _COMPONENT.search(text):
        if match[2] == "多大" and match[1] not in ("水箱", "电池"):
            return None
        return _Target(match.start(), (_names(match[0]),))
    if match := _METRIC.search(text):
        unit = match["unit"] or ""
        return _Target(match.start(), (_names(match["name"]),), unit)
    if match := _PRICE.search(text):
        return _Target(match.start(), (_names("费用"),))
    if match := _TIME.search(text):
        return _Target(match.start(), (_LENGTH,), match["unit"] or "")
    return None


def split_question(plan: Plan) -> tuple[Plan, ...]:
    """Return two fact plans in question order, or leave the original search alone."""
    text = plan.query.strip()
    if (
        plan.intent not in ("fact", "lookup")
        or plan.clarify
        or not _ASK.search(text)
        or _UNSAFE.search(text)
    ):
        return ()
    clauses = _JOIN.split(text.rstrip("。？?！! "), maxsplit=2)
    if len(clauses) == 3 and not _target(clauses[0]) and not _JOIN.search(clauses[2]):
        # A comma may introduce the common setting before the pair.
        head, left, right = map(str.strip, clauses)
        if not head or not text[len(head) :].lstrip().startswith(("，", ",")) or not left:
            return ()
        left = head + "，" + left
    elif len(clauses) == 2:
        left, right = map(str.strip, clauses)
    else:
        return ()
    first, second = _target(left), _target(right)
    if not first or not second or second.start or not first.start:
        return ()
    # The analyzer can add an implicit elapsed-time group to e.g. 几天到账.
    # Do not silently discard a caller-supplied requirement absent from the text.
    if any(not group or not all(group) for group in plan.groups):
        return ()
    implicit = [g for g in plan.groups if not any(term in text for term in g)]
    if implicit and not set(implicit).issubset(analyze(text, anchors=plan.must).groups):
        return ()
    # The common dimension (人数 or 耗时) can repeat. The actual target
    # must be different, e.g. 报名 and 到场, not two names for one rate.
    if any(
        set(a.groups[0]).intersection(g)
        for a, b in ((first, second), (second, first))
        for g in b.groups
    ):
        return ()
    prefix = left[: first.start]
    subject = prefix.rstrip("，, ").removesuffix("的").strip()
    if not subject or _ASK.search(subject) or re.search(r"[，/／]|\bvs\b", subject, re.I | re.ASCII):
        return ()
    # An explicit measurement unit belongs only to its own target. Every
    # other hard limit must be accounted for in the shared subject.
    shared = tuple(t for t in plan.must if t in subject)
    if set(plan.must).difference(shared, (first.unit, second.unit)):
        return ()
    days = tuple(_DAY.findall(subject))
    topic = analyze(subject, anchors=shared + days)
    if topic.clarify or not (topic.groups or set(topic.must).difference(days)):
        return ()
    if not set(shared).issubset(topic.must):
        return ()

    def part(t: _Target, question: str) -> Plan:
        hard = topic.must
        if t.unit and t.unit not in hard:
            hard += (t.unit,)
        return Plan(query=question, intent="fact", groups=topic.groups + t.groups, must=hard)

    return part(first, left), part(second, prefix + right)


def explicit_subject(text: str) -> str | None:
    """The left side of a complete metric or capability, never a guessed entity."""
    if _JOIN.search(text) or re.search(
        r"[、/／&比]|哪个|二者|一起|如果|(?:它|这个|那款)|还是|或者|分别|两[种款个]|(?:更|最)[快慢高低]",
        text,
    ):
        return None
    cut = _METRIC.search(text) or re.search(r"(?:是否)?支持[\w ]{2,16}吗$", text)
    if not cut:
        return None
    prefix = text[: cut.start()].removesuffix("的").strip()
    if not re.fullmatch(r"[\w .+-]{2,32}", prefix) or _ASK.search(prefix):
        return None
    return prefix


def is_metric(text: str) -> bool:
    return _METRIC.fullmatch(text) is not None


def metric_name(question: str) -> str:
    match = _METRIC.search(question)
    return match["name"] if match else ""
