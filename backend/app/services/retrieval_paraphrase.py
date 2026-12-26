"""A single, optional retry for closed Chinese question forms.

The original request stays on the plan. A lookup phrase can locate a row,
but only a complete local statement with the same roles can support it.
"""

import re
from dataclasses import dataclass, replace

from app.services.retrieval_speech import request_body
from app.services.retrieval_types import Plan

_NAME = r"(?P<name>[\u3400-\u9fff]{2,20}?)"
_FEE = re.compile(
    r"(?:(?:开|买|办|订)一?个)?" + _NAME + r"(?:(?:要|得)?(?:花|交|付)?多少钱(?P<after>一个月|一年)|"
    r"(?P<before>一个月|一年|每月|每年)(?:要|得)?(?:花|交|付)?多少钱)"
)
_INTERVAL = re.compile(
    _NAME + r"(?:那个|的)?(?P<action>(?:自动)?(?:保存|备份|上传|下载|同步|更新|刷新|清理))"
    r"[，,]?(?:每隔|隔)?多久(?P<verb>存|备|传|做|执行|进行|保存|备份|上传|下载|同步|更新|刷新|清理)?一[次回]"
)
_AWARD = re.compile(_NAME + r"(?:拿到|拿|得|获得)了(?P<award>[\u3400-\u9fff]{1,10}奖)")
_UNSAFE = re.compile(
    r"不|未|没有|别|非|无|曾经|将要|之前|之后|以及|或者|还是|是否|哪个|其他|多少|谁|如果|假如|几|各|两家|前者|后者"
)
_NUMBER = r"\s*\d+(?:\.\d+)?\s*"


_RIDER = re.compile(
    r"未|已|失效|旧|拟|假|计划|试|样|演示|取消|非|不|待|曾|仅|优惠|历史|原价|过期|模拟|预|讨论|错误|限定|条件|如果|假如|改价|作废|到期|生效|版本|去年|明年|年内|季度|[0-9]{4}年|[?？]"
)
_DENIED = re.compile(
    r"的(?:说法|表述|消息|传闻|结论|报道|描述)(?:是|并)?(?:不正确|不准确|不实|错误|有误|不成立|不属实|并非事实)"
    r"的?(?=[，,。.!！；;\n]|$)"
)


def disavowed(quote: str) -> bool:
    return bool(_DENIED.search(quote))


@dataclass(frozen=True, slots=True)
class Reading:
    plan: Plan
    statement: re.Pattern[str]

    def supports(self, quote: str) -> bool:
        text = quote.strip()
        heading, sep, rest = text.partition("\n")
        if sep and heading.startswith("#"):
            if _RIDER.search(heading):
                return False
            text = rest.strip()
        return self.statement.fullmatch(text) is not None


def prepare(original: Plan) -> Reading | None:
    """Decline marked scopes and modifiers that the small grammar cannot bind."""
    if (
        original.intent not in ("lookup", "fact")
        or original.clarify
        or original.must
        or len(original.query) > 80
    ):
        return None
    query = request_body(original.query.strip()).rstrip("吗呢呀啊？?。")
    if match := _FEE.fullmatch(query):
        period = match["before"] or match["after"]
        word = "月费" if period.endswith("月") else "年费"
        claim = rf"(?:的)?(?:套餐)?{word}(?:是|为)?{_NUMBER}元"
    elif match := _INTERVAL.fullmatch(query):
        word = match["action"]
        stem = word.removeprefix("自动")
        if match["verb"] not in (None, "做", "执行", "进行", stem) and match["verb"] not in stem:
            return None
        claim = rf"每隔?{_NUMBER}(?:秒|分钟|小时|天|周|个月){word}一次(?:草稿|文件|数据)?"
    elif match := _AWARD.fullmatch(query):
        word = match["award"]
        claim = rf"(?:获得|荣获|获|拿到)了?{word}"
    else:
        return None
    name = match["name"]
    if _UNSAFE.search(name + word):
        return None
    proof = re.compile(re.escape(name) + claim + r"[。.]?")
    return Reading(replace(original, groups=((name,), (word,))), proof)
