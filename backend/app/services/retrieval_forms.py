"""Distinguish a field's completion state from the actual value recorded in it."""

import re

from app.services.retrieval_match import literal_match
from app.services.retrieval_terms import NUMBER_PATTERN, UNIT_PATTERN
from app.services.retrieval_types import Plan

_FIELD = r"(?:记录表|登记表|测量表|统计表|结果表|表格|数据栏|数值栏|结果栏|记录栏|字段)"
_STATUS = re.compile(
    rf"(?P<field>{_FIELD})\s*(?:"
    r"(?:是否|有没有)(?:已经?|完成)?填(?:写|报)?(?:完|好|完成)?了?"
    r"|(?:已经?)?填(?:写|报)?(?:完|好|完成)?了?(?:吗|没有|没)"
    r"|的?填(?:写|报)状态(?:是什么|如何)?)\s*[？?。]?$"
)
_FILLED = re.compile(
    r"(?:(?:尚|仍|还|暂)?(?:未|没(?:有)?)(?:完成)?填(?:写|报)?"
    r"|(?:已(?:经|完成)?|现已)填(?:写|报)?|填(?:写|报)?(?:完|好|完成|了))"
    r"(?:完毕|完成|完|好)?了?[！!\.\s]*"
)
_CONDITIONAL = re.compile(
    r"如果|假如|假设|除非|倘若|只要|只有|一旦|当(?!前|天)|若|例如|示例|(?:请|需要?)确认"
)
_QUANTITY = re.compile(r"多少|多[高低重快长大久]|几(?:分钟|秒|次|天|度|元)|数值|读数|测量值|实测值")
_VALUE = re.compile(
    rf"(?:{NUMBER_PATTERN}|[零〇两一二三四五六七八九十百千万]+)\s*({UNIT_PATTERN}|分贝|dB|度)(?![A-Za-z])"
)
_CLAUSE = re.compile(r"[，；;。\n]|(?<!\d),|,(?!\d)")


def status_question(text: str) -> re.Match[str] | None:
    return _STATUS.search(text) if "填" in text else None


_UNAVAILABLE = re.compile(
    r"(?:待|需|可|应|请|未|没有|没|已)填(?:写|报)?|填(?:写|报)?(?:完|好|完成|了)"
    r"|(?:空白|空缺|暂缺|留空|为空|未录入|未登记)"
)
_CONFIRMED = re.compile(
    r"\s*(?:但|而|现已)?(?:后来|后续|最终|实际|重新|随后|现已)(?:实测|测得|复测|测出)(?:值|结果)?"
    r"\s*(?:为|是|[:：])?\s*"
)
_METRIC = re.compile(r"延迟|时延|耗时|响应时间|功耗|功率|温度|噪声|速[率度]|费用|价格|准确率|召回率")
_UNIT_FOR = (
    (
        re.compile(r"延迟|时延|耗时|响应时间"),
        re.compile(r"毫秒|秒钟?|微秒|纳秒|分钟|个?小时|[µμmnu]?s"),
    ),
    (re.compile(r"功耗|功率"), re.compile(r"[µmkMG]?W|[毫千]?瓦")),
    (re.compile(r"温度"), re.compile(r"℃|℉|°[CF]|度")),
    (re.compile(r"噪声"), re.compile(r"分贝|dB")),
)


def _matches(plan: Plan, clause: str) -> bool:
    return all(any(literal_match(term, clause) for term in g) for g in plan.groups) and all(
        literal_match(term, clause) for term in plan.must
    )


def stated(plan: Plan, field: str, text: str) -> bool:
    """The named field and its status must belong to the same clause."""
    if _CONDITIONAL.search(text):
        return False
    for clause in _CLAUSE.split(text):
        start = clause.find(field)
        if start >= 0 and _matches(plan, clause):
            tail = clause[start + len(field) :].lstrip(" ：:")
            if _FILLED.fullmatch(tail):
                return True
    return False


def lacks_value(plan: Plan, text: str) -> bool:
    """A row number or an observation of a different field cannot fill the gap."""
    if plan.intent not in ("fact", "lookup") or not _UNAVAILABLE.search(text):
        return False
    # A shared-subject split may leave the first metric without 多少.
    if not (_QUANTITY.search(plan.query) or _METRIC.search(plan.query)):
        return False
    previous_gap = False
    for clause in _CLAUSE.split(text):
        if _UNAVAILABLE.search(clause):
            previous_gap = _matches(plan, clause)
            continue
        if value := _VALUE.search(clause):
            if _matches(plan, clause):
                return False
            # A short, explicitly confirmed reading may refer to the previous
            # field. It must not introduce a new subject, metric or dimension.
            if previous_gap and _CONFIRMED.fullmatch(clause[: value.start()]):
                if any(
                    label.search(plan.query) and units.fullmatch(value[1]) for label, units in _UNIT_FOR
                ):
                    return False
        previous_gap = False
    return True
