"""Match the effective fields of one authorised entry. Never builds text across fields."""

import re
from collections.abc import Callable, Iterable

from app.services.retrieval_terms import NUMBER_PATTERN, UNIT_PATTERN
from app.services.retrieval_types import Plan

# Case matters for measurement units. The parser preserves its original spelling.
_QUANTITY = re.compile(rf"(?P<value>{NUMBER_PATTERN})(?:[^\S\r\n]*(?P<unit>{UNIT_PATTERN}))?")
_UNIT_ALONE = re.compile(UNIT_PATTERN)
_HAN_DIGITS = "零〇一二两俩三四五六七八九十百千万亿"
_HAN_QUANTITY = re.compile(rf"[{_HAN_DIGITS}]+(?:点[{_HAN_DIGITS}]+)?(?:{UNIT_PATTERN}|月|日)")
_MODEL = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.+#/-]*")
_SIGN = r"[+−-]"
# A capacity, a throughput and an energy quantity must not be interchanged.
# A trailing directory slash or the end of a Markdown table still counts.
_UNIT_END = (
    r"(?![a-zA-Z0-9²³]|(?<=瓦)(?:时|小时)|(?<=升)(?:级|高|温|至|到|降|值|幅|了)|(?<=米)(?:每|[/／]秒)|[^\S\r\n]*(?:[/／·⋅*][^\S\r\n]*(?:[a-zA-Z]|秒|分|时|天|小[时時])"
    r"|每(?:秒|分钟|小时)|\^[23]))"
)
_NEGATIVE_VALUE = re.compile(r"(?:[+−-]|零下|负数?)[^\S\r\n]*$")
_SPACE = re.compile(r"[^\S\r\n]+")
_WORDS = re.compile(r"[a-zA-Z0-9]+|[\u3400-\u9fff]+")
_ASCII = re.ASCII | re.IGNORECASE
_TREND = re.compile(
    r"上升|提升|增加|提高|增长|上涨|涨到|升至|升到|下降|降低|减少|缩短|减少到|降至|降为|降到|降了"
)
_ASSERTION = re.compile(
    _TREND.pattern + "|"
    r"(?:续(?:费|订|期)|续了费|(?:已|未|没|不|没有)续(?:费|订|期))|"
    r"(?:已(?:经)?|现已|正式)?(?:支持|允许|兼容|开放|通过|提供|启用|上线|生效|完成|"
    r"可(?:以|用|下载|导出|访问|离线|查|读|写|运行)|能够|必须|包含|需要|具有|具备|"
    r"免费|付费|发布|联网|收费|授权|确认|采纳|批准|成功|接入|采用|开源)"
    r"|(?:不|未|无法|没有|禁止|并非|不能|无需)(?:支持|允许|兼容|开放|通过|必须|需要|提供|能|可|联网|收费|免费|付费)"
)
_DENIED = re.compile(
    r"(?:并非|不是|没有|未能|无法|未|没|不|无需|禁止|不能|未必|不一定)"
    r"(?:[^\S\r\n]{0,3}(?:再|已|已经|正式|完全|全面|直接|继续|对外|实际|真正|确认|说)){0,2}"
    r"[^\S\r\n]*$"
)
_BILLING = re.compile(r"(?:免费|收费|付费)")
_FEE_DENIAL = re.compile(r"(?:不需要|不必|不用|无须|非|免)\s*$")
_NEGATED_PREDICATE = re.compile(
    r"^(?:不再|不能|没有|并非|无法|禁止|不|未)(?=支持|允许|兼容|开放|通过|必须|需要|提供|能|可|联网|收费|免费|付费)"
)
Predicate = Callable[[str], bool]


def _escaped(term: str) -> str:
    return r"[^\S\r\n]+".join(re.escape(part) for part in _SPACE.split(term))


def _compile(term: str) -> Predicate:
    term = term.strip()
    if not term or "\x00" in term:
        return lambda _: False
    quantity = _QUANTITY.fullmatch(term)
    if quantity:
        value, unit = quantity.groups()
        # A decimal component, a larger number or a negative value is not an
        # occurrence of this positive number. Preserve the minus sign, even
        # with a thin space between the sign and the number.
        sign = ""
        if value.startswith(("-", "−")):
            sign, value = r"[-−][^\S\r\n]*", value[1:]
        elif value.startswith("+"):
            sign, value = r"\+[^\S\r\n]*", value[1:]
        pattern = rf"(?<!\d)(?<!\d[.,])(?<!{_SIGN}){sign}{re.escape(value)}(?!\d|[.,]\d)"
        if unit:
            pattern += rf"[^\S\r\n]*{re.escape(unit)}{_UNIT_END}"
        elif "." in value:
            pattern += r"(?![a-zA-Z]|[-+_][a-zA-Z0-9])"
        regex = re.compile(pattern)
        if not sign:
            return lambda field: any(
                not _NEGATIVE_VALUE.search(field[max(0, match.start() - 12) : match.start()])
                for match in regex.finditer(field)
            )
    elif _HAN_QUANTITY.fullmatch(term) and not _UNIT_ALONE.fullmatch(term):
        regex = re.compile(rf"(?<![{_HAN_DIGITS}点\d]){re.escape(term)}{_UNIT_END}")
    elif term in {"米", "升", "克", "秒", "瓦", "元", "瓦时", "小时"}:
        prefix = {
            "米": "微毫纳厘分千方",
            "克": "千毫微",
            "升": "毫微",
            "秒": "微毫纳",
            "元": "万亿美欧日港",
            "瓦": "微毫千兆万",
            "瓦时": "微毫千兆万",
            "小时": "瓦",
        }[term]
        regex = re.compile(rf"(?<![{prefix}]){re.escape(term)}{_UNIT_END}")
    elif _UNIT_ALONE.fullmatch(term) and (len(term) > 1 or term in "WVA"):
        regex = re.compile(rf"(?<![a-zA-Z]){re.escape(term)}{_UNIT_END}")
    elif _MODEL.fullmatch(term):
        end = r"(?![a-zA-Z0-9]|[-+_/][a-zA-Z0-9]|\+\+|#)"
        if any(ch.isdigit() for ch in term):
            end += r"(?![.]\d)"
        regex = re.compile(rf"(?<![a-zA-Z0-9])(?<![a-zA-Z0-9][_/+-]){re.escape(term)}{end}", _ASCII)
    elif term == "费用":
        # “付费用户” and “免费用量” do not name a monetary amount.
        regex = re.compile(r"费用(?!户|量)")
    elif _ASSERTION.match(term):
        # A prefix of opposite polarity is not a positive occurrence. Check every
        # occurrence, not just the first (desktop vs mobile, previous vs current).
        # Open questions carry their subject, not an asserted predicate.
        regex = re.compile(_escaped(term), _ASCII)

        billing = _BILLING.match(term)

        def affirmed(text):
            return any(
                not _DENIED.search(text[max(0, m.start() - 14) : m.start()])
                and not (billing and _FEE_DENIAL.search(text[max(0, m.start() - 14) : m.start()]))
                for m in regex.finditer(text)
            )

        return affirmed
    elif not re.search(r"[a-zA-Z\s]", term):
        return lambda field: term in field
    else:
        regex = re.compile(_escaped(term), _ASCII)
    return lambda field: regex.search(field) is not None


def needs_predicate(term: str) -> bool:
    """A claim about polarity or direction requires local support."""
    return bool(_ASSERTION.match(term)) and not term.startswith(("付费版", "收费版", "免费版"))


def literal_match(term: str, text: str) -> bool:
    """Exact content/locator membership with the same token boundaries on both paths."""
    return _compile(term)(text)


def _needle(term: str) -> str:
    # SQLite LIKE folds ASCII only. A run must be present even when unit spacing
    # or the spelling of a minus sign changes. Punctuation-only terms skip this hint.
    quantity = _QUANTITY.fullmatch(term)
    if quantity and quantity["unit"]:
        term = quantity["value"] + " " + quantity["unit"]
    return max(_WORDS.findall(term), key=len, default="")


def prefixes(plan: Plan) -> tuple[str, ...]:
    """An optional SQL OR prefilter. Never narrow a choice to just its first synonym."""
    if plan.must:
        token = max(map(_needle, plan.must), key=len)
        return (token,) if token else ()
    terms = plan.query.split()
    if not plan.groups:
        token = max(map(_needle, terms), key=len, default="")
        return (token,) if token else ()
    # The raw question can itself be the title of an imported Q&A. Keep both
    # paths even when its paraphrase and the words in the query do not overlap.
    raw = max(map(_needle, terms), key=len, default="")
    if not raw:
        return ()
    options = []
    for group in plan.groups:
        if not group:
            return ()
        choices = tuple(dict.fromkeys(map(_needle, group)))
        if "" in choices:
            continue
        if not any(choice in raw for choice in choices):
            choices += (raw,)
        if len(choices) <= 8:
            options.append(choices)
    return min(options, key=lambda v: (len(v), -min(map(len, v))), default=())


def _all(conditions: Iterable[tuple[Predicate, ...]], fields: tuple[str, ...]) -> bool:
    return all(any(test(text) for test in group for text in fields) for group in conditions)


_PRICED = re.compile(
    rf"(?<![不免未非])(?:收费|付费|收取|定价|售价|月费|年费)(?:为|是|[:：])?\s*"
    rf"(?:{NUMBER_PATTERN}|[{_HAN_DIGITS}]+(?:点[{_HAN_DIGITS}]+)?)\s*元"
)


def price_phrase(group):
    """Only expand the price concept. A literal fee filter keeps its own polarity."""
    return _PRICED.search if "多少钱" in group and "价格" in group else None


def matcher(plan: Plan) -> Callable[..., str]:
    """Compile once per question. Concept dimensions are OR within, AND between groups."""
    words = tuple(dict.fromkeys(plan.query.split()))
    literal = tuple((_compile(word),) for word in words)
    required = tuple((_compile(word),) for word in plan.must)
    groups = tuple(
        tuple(_compile(term) for term in group) + ((extra,) if (extra := price_phrase(group)) else ())
        for group in plan.groups
    )
    valid = all(groups)

    def check(*, title: str, body: str, tags: tuple[str, ...] = ()) -> str:
        fields = (title, *tags, body)
        if not valid or not _all(required, fields):
            return ""
        direct = bool(literal) and _all(literal, fields)
        understood = bool(groups or required) and _all(groups, fields)
        if direct:
            return "both" if understood and groups else "literal"
        return "semantic" if understood else ""

    return check


_CLAUSES = re.compile(
    r"[，；;]|(?<!\d),|,(?!\d{3}(?:\D|$))|(?<!不)但(?:是)?|然而|而是|(?=仅支持|只支持)"
)
_JUDGMENT = re.compile(
    r"支持|允许|兼容|开放|通过|提供|启用|上线|生效|完成|可以|能够|必须|需要|包含|具备|可用|"
    r"免费|收费|发布|联网|授权|确认|采纳|批准|成功|接入|采用|开源"
)
_CURRENT = re.compile(r"现已|目前|现在|当前|如今|最新|改为|不再|现行")
_VALUE = re.compile(r"\d")
_RELEASE_LABEL = re.compile(r"(.{1,70}?)\s*(\d+(?:\.\d+)+)")
_ANOTHER_RELEASE = re.compile(
    rf"(?<![\d.])\d+(?:\.\d+)+(?![\d.]|\s*(?:{UNIT_PATTERN}|千克|公斤|毫克|米|厘米|毫米))"
)
_TEST_PREFIX = re.compile(
    r"^(?:(?:本次|此次|这次|仅|只)?(?:实测|复测|评测|验证|测试|测了|测试了)(?:的是|的)?\s*)"
)


def _release_prefix(groups, parts):
    """A standalone queried product + version before a comma is a label, not a reading."""
    if len(parts) < 2 or any(_ANOTHER_RELEASE.search(part) for part in parts[1:]):
        return False
    label = _RELEASE_LABEL.fullmatch(parts[0].strip())
    if not label:
        return False
    names = {term.casefold() for group in groups for term in group}
    subject = label[1].strip().casefold()
    return label[2] in names and (subject in names or _TEST_PREFIX.sub("", subject) in names)


# “Product supports A, [it] does not support B” inherits only the subject.
# A new explicit subject or a price in the other clause cannot supply support.
_FOLLOWS = re.compile(
    r"^\s*(?:但|也|而|仍|并|暂时?|尚|目前|现在|还|已|只|仅|同时|则|同样|不再|不|未|不能|没有|无法)*支持"
)


def _capability(parts, groups, facet):
    supported = {i for i, part in enumerate(parts) if any(literal_match(t, part) for t in facet)}
    relevant = supported.copy()
    for group in groups:
        if group is facet:
            continue
        named = {i for i, part in enumerate(parts) if any(literal_match(t, part) for t in group)}
        if not named:
            continue
        for i in sorted(supported):
            if i and i - 1 in named and i - 1 in supported and _FOLLOWS.match(parts[i]):
                subject = parts[i - 1].partition("支持")[0]
                if any(literal_match(t, subject) for t in group):
                    named.add(i)
        relevant.intersection_update(named)
    return bool(relevant)


def local_evidence(groups: tuple[tuple[str, ...], ...], text: str) -> bool:
    """Do not attach a matching predicate or value to a competing clause.

    Open questions still get the complete passage, including negative
    conclusions and qualifications. Only a contested binding is narrowed.
    """
    if not groups or not _CLAUSES.search(text):
        return True
    facet = next((g for g in groups if g[0] == "支持" and "不支持" in g), None)
    asserted = [g for g in groups if g is not facet and _ASSERTION.match(g[0])]
    numeric = any(
        _QUANTITY.fullmatch(group[0]) or _HAN_QUANTITY.fullmatch(group[0]) for group in groups
    )
    if not facet and not asserted and not numeric:
        return True
    parts = tuple(part for part in _CLAUSES.split(text) if part.strip())
    if facet and not _capability(parts, groups, facet):
        return False
    judgments = {i for i, part in enumerate(parts) if _JUDGMENT.search(part)}
    values = {i for i, part in enumerate(parts) if _VALUE.search(part)}
    trends = {i for i, part in enumerate(parts) if _TREND.search(part)}
    if numeric and len(values) > 1 and _release_prefix(groups, parts):
        values.discard(0)
    competing = set()
    if asserted and len(judgments) > 1:
        competing.update(judgments)
    if numeric and len(values) > 1:
        competing.update(values)
    if numeric and len(trends) > 1:
        competing.update(trends)
    if not competing:
        return True
    relevant = competing.copy()
    for group in groups:
        shared = {i for i in competing if any(literal_match(term, parts[i]) for term in group)}
        if shared:
            relevant.intersection_update(shared)
            if not relevant:
                return False
    # Explicit current wording supersedes an older statement of the same
    # capability. A clause about a different feature does not cancel it.
    for group in asserted:
        predicates = tuple(_NEGATED_PREDICATE.sub("", term) for term in group)
        current = {
            i
            for i in judgments
            if _CURRENT.search(parts[i]) and any(term in parts[i] for term in predicates)
        }
        if current and not relevant.intersection(current):
            return False
    return True
