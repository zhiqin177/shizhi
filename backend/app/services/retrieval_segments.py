"""Conservative, sentence-local recovery of unsegmented Chinese queries.

A probe is request-local. Its hints are only necessary SQL substrings. Never
use a title, another sentence or the raw-query shortcut to satisfy a condition.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, replace

from app.services.retrieval_intent import _ALIASES, _duration_terms, analyze, evidence_plans
from app.services.retrieval_match import (
    literal_match,
    local_evidence,
    matcher,
    needs_predicate,
    prefixes,
    price_phrase,
)
from app.services.retrieval_terms import NUMBER_PATTERN
from app.services.retrieval_types import Plan

_COUNT = rf"(?:{NUMBER_PATTERN}|[零〇一二两三四五六七八九十百千万半]+)"
# Keep clock readings, calendar dates and durations distinct.
_UNITS = {
    "毫秒": r"毫秒|ms(?![a-zA-Z])",
    "秒": r"秒钟?|s(?![a-zA-Z])",
    "分钟": r"分钟|min(?![a-zA-Z])",
    "小时": r"个?小时|h(?![a-zA-Z])",
    "工作日": r"个?工作[日天]",
    "自然日": "个?自然日",
    "天": r"天|自然日|日(?=内|左右|[。；，,\s]|$)",
    "周": "个?(?:周|星期)",
    "星期": "个?(?:周|星期)",
    "个月": "个月",
    "月": "月(?!内|后|前)",
    "月份": "月",
    "年": "年",
    "点": r"(?:点|时|[：:]\d\d)",
    "号": r"[号日]",
}
_SCALE = re.compile(
    r"(?:几|多少)\s*(?P<unit>个月|(?:个\s*)?(?:工作日|自然日|星期|小时|周)|毫秒|秒|分钟|天|月份?|年|点|号)"
    r"(?P<side>[以之]?[前后])?"
)
_EVENT = re.compile(r"(?P<event>[\u3400-\u9fff]{2})[以之]?(?P<side>[前后])")
_INTERVAL = re.compile(
    rf"(?<![-+\d−a-zA-Z.])(?P<amount>{_COUNT})\s*"
    r"(?P<unit>个?(?:小时|工作日|自然日|星期)|个月|天|周|分钟|毫秒|秒钟?|ms|s|min|h)(?![a-zA-Z])"
    r"(?P<side>[以之]?[前后])?"
)
_OUTLINE = re.compile("提纲|大纲|目录|提问清单")
_CURRENCY = re.compile(rf"{_COUNT}\s*(?:万元|元|块钱)")
_LEADING_MODAL = re.compile(r"(?>需要?|要|大概|通常|约|得|等|用|为|是|了|还|能)+$")
_CLAUSES = re.compile(r"[，；;]|(?<!\d),|,(?!\d{3}(?:\D|$))")
_REVISION = r"(?:改版|修订|改动|修改|更新|换版|更正|变更|调整)"
_REVISED = re.compile(rf"(?<![未没不]){_REVISION}(?:为|成|了|[\u3400-\u9fff]{{0,6}}[以之]?后)")
_RESCHEDULED = re.compile(r"(?<![未没不])(?:改|更改|调整|变更|推迟|延期|延后|顺延|改期)(?:为|到|至)")

# A time adjunct can contain a transitive action, not just its final two
# characters. Keep its object if the question specifies one.
_ACTIONS = (
    ("关闭", "关掉"),
    ("打开", "开启"),
    ("启用",),
    ("停用",),
    ("卸载",),
    ("安装",),
    ("删除", "删掉"),
    ("注销",),
    ("退出",),
    ("退订",),
    ("登录", "登陆"),
    ("取消",),
    ("提交",),
    ("修改",),
    ("保存",),
    ("清除", "清空"),
)
_FORMS = {verb: forms for forms in _ACTIONS for verb in forms}
_ACTION = re.compile(r"(" + "|".join(_FORMS) + r")了?([\u3400-\u9fff]{0,8})$")
_BOUNDARY = re.compile(r"[\s，。；！？,;\n]|[前后]|然后|再|并且|但是")
_INTRANSITIVE = {"开演": ("开演", "开场"), "开场": ("开场", "开演")}
_NEGATED = re.compile(r"(?:未|没|没有|不|无法|不能|拒绝|禁止|无需)(?:再|曾|能|成功)?\s*$")
_WEEKDAY = re.compile(r"(?:星期|礼拜|周)([一二三四五六日天])(?!次|份|个月|小时)")
_DURATION = re.compile(r"历时|时长|用时|耗时|持续时间|要等|等待|提前")
_LENGTH = re.compile(r"多久|多长时间")
_VISIT = re.compile(r"(?:能不能|能否|可不可以|可以|能)去(?:吗|呢)?[？?]?$")
_ACCESS = re.compile(r"(?:能|可以?)去|接待|开放|闭馆|闭门|闭园|开馆|营业|开门|关门|歇业|休息|谢客")
_REST_AREA = re.compile(r"休息[区室厅处间站]")
# A price per billing period is distinct from an elapsed interval. In
# particular, “一个月后” still requires a duration and ordering marker.
_MONTH = ("月费", "每月", "每个月", "按月", "月度费用", "月度价格", "一个月", "1个月", "/月")
_MONTHLY = re.compile(
    r"月费|每个?月|按月|月度(?:费用|价格)|(?<![第一二三四五六七八九十\d])(?:一|1)个月(?![以之]?[前后]|内|以来)|/月"
)
_PRICE = re.compile(r"多少钱|收费多少|价格|费用|月费|价钱")
_MONEY = re.compile(rf"(?:{_CURRENCY.pattern}|[￥¥]\s*{_COUNT})")
_PRICE_LINK = re.compile(
    r"(?:[ \t：:=]|收费|收取|费用|价格|价钱|租金|支付|付费|需|要|花|仅|约|共|为|是|的|人民币)*"
)


def _monthly_price(query: str) -> bool:
    return bool(
        _MONTHLY.search(query)
        and _PRICE.search(query)
        and not re.search(
            r"连续|过去|已经|上个月|下个月|总共|合计|一共|花了|多长时间|多久|几个月", query
        )
    )


def _priced_per_month(sentence: str) -> bool:
    for part in _CLAUSES.split(sentence):
        if re.search(r"年费|季费|每年|每季|每天|日费", part):
            continue
        for m in _MONTHLY.finditer(part):
            link = _PRICE_LINK.match(part, m.end())
            if _MONEY.match(part, link.end()):
                return True
            if any(not part[c.end() : m.start()].strip() for c in _MONEY.finditer(part, 0, m.start())):
                return True
    return False


def _action(prefix: str):
    end = _BOUNDARY.split(prefix[-16:])[-1]
    match = _ACTION.search(end)
    if not match or _NEGATED.search(prefix[: len(prefix) - len(end) + match.start()]):
        return None
    verb, obj = match.groups()
    if re.search(r"失败|未完成|出错|异常|中断", obj) or _ACTION.search(obj):
        return None
    return verb, obj


@dataclass(frozen=True, slots=True)
class _Event:
    phrase: str
    name: str
    side: str
    obj: str | None

    @property
    def alternatives(self) -> tuple[str, ...]:
        if self.obj is None:
            return _INTRANSITIVE.get(self.name, _ALIASES.get(self.name, (self.name,)))
        if not self.obj:
            return _FORMS[self.name]
        return tuple(
            phrase
            for v in _FORMS[self.name]
            for phrase in (v + self.obj, v + "了" + self.obj, self.obj + v, self.obj + "被" + v)
        )

    def applies(self, before: str) -> bool:
        if self.obj is None:
            return any(
                before.endswith(form) and not _NEGATED.search(before[: -len(form)])
                for form in self.alternatives
            )
        action = _action(before)
        if not action or action[0] not in _FORMS[self.name]:
            return False
        return (
            not self.obj
            or action[1] == self.obj
            or (not action[1] and before.endswith(self.alternatives))
        )


def _changed(event: str, sentence: str) -> bool:
    # A changed state can be expressed as a result rather than a time adjunct.
    # The retrieval layer still checks the actual object and direction.
    if event in _ALIASES["延期"] or event in _ALIASES["改期"]:
        return bool(_RESCHEDULED.search(sentence))
    return bool(re.fullmatch(_REVISION, event) and _REVISED.search(sentence))


@dataclass(frozen=True, slots=True)
class _Time:
    units: tuple[tuple[re.Pattern, str], ...]
    events: tuple[_Event, ...]
    monthly: bool
    visit: re.Pattern | None

    def fits(self, sentence: str) -> bool:
        if self.monthly and not _priced_per_month(sentence):
            return False
        if self.visit and not any(
            # Availability of a lounge says nothing about admission to the venue.
            self.visit.search(part) and _ACCESS.search(_REST_AREA.split(part, 1)[0])
            for part in _CLAUSES.split(sentence)
        ):
            return False
        for pattern, focus in self.units:
            if not pattern.search(sentence):
                return False
            # An independent retention or refund period cannot explain downtime.
            if focus and _CLAUSES.search(sentence):
                for part in _CLAUSES.split(sentence):
                    if focus in part and _INTERVAL.search(part) and not pattern.search(part):
                        return False
        for event in self.events:
            # An unrelated “退房前” cannot rescue a conflicting “入住后”.
            positions = set()
            for m in _EVENT.finditer(sentence):
                before = sentence[: m.start("side")].removesuffix("以").removesuffix("之")
                if event.applies(before):
                    positions.add(m["side"])
            if not positions and event.side == "后" and _changed(event.name, sentence):
                continue
            if positions != {event.side}:
                return False
        return True


def _timing(query: str) -> _Time:
    units = []
    monthly = _monthly_price(query)
    for m in _WEEKDAY.finditer(query):
        day = "[日天]" if m[1] in "日天" else m[1]
        units.append((re.compile(r"(?:周|星期|礼拜)" + day), ""))
    visit = units[0][0] if units and _VISIT.search(query) else None
    if _LENGTH.search(query) and (
        _DURATION.search(query) or re.search(r"[前后](?:还|要|得|有)?多久", query)
    ):
        units.append((_INTERVAL, ""))
    for m in _SCALE.finditer(query):
        key = "".join(m["unit"].split())
        if key != "个月":
            key = key.removeprefix("个")
        suffix = r"[以之]?" + m["side"][-1] if m["side"] else ""
        focus = _LEADING_MODAL.sub("", query[: m.start()].rstrip())[-2:]
        start = r"(?<![月\d零〇一二两三四五六七八九十百千万])" if key == "天" else ""
        pattern = re.compile(rf"{start}{_COUNT}\s*(?:{_UNITS[key]}){suffix}")
        units.append((pattern, focus if len(focus) == 2 else ""))
    events = []
    text = _SCALE.sub(" ", query)
    for m in _INTERVAL.finditer(text):
        if monthly and m[0] in ("一个月", "1个月"):
            continue
        suffix = r"[以之]?" + m["side"][-1] if m["side"] else ""
        # The original planner accepts forms such as 两小时 / 2个小时.
        if m["amount"][0].isascii() or m["amount"].startswith("−"):
            value = re.escape(m["amount"]) + r"\s*" + m["unit"]
        else:
            equivalent = _duration_terms(m["amount"] + m["unit"], query)
            forms = []
            for term in equivalent:
                if digits := re.match(r"\d+", term):
                    forms.append(digits[0] + r"\s*" + re.escape(term[digits.end() :]))
                else:
                    forms.append(re.escape(term))
            value = "(?:" + "|".join(forms) + ")"
        pattern = re.compile(
            r"(?<![-\d.+−零〇一二两三四五六七八九十百千万])" + value + r"(?![a-zA-Z])" + suffix
        )
        units.append((pattern, ""))
    text = _INTERVAL.sub(" ", text)
    for m in _EVENT.finditer(text):
        event = m["event"]
        # Exclude grammatical uses like 提前, 目前, 最后 and historical references.
        if event.endswith(("提", "目", "当", "最", "然", "随", "今", "先", "以", "之")):
            continue
        if event.endswith("延") and event not in _ALIASES["延期"]:
            continue
        if event.endswith("售") and text[m.end() :].startswith(("服务", "问题", "保障", "支持")):
            continue
        if event in ("恢复", "还原", "查看", "查找", "回到", "回滚", "搜索", "检索", "查阅"):
            continue
        if text[m.end() :].startswith(
            ("台", "端", "缀", "续", "往", "置", "景", "果", "门", "面", "后")
        ):
            continue
        before = text[: m.start("side")].removesuffix("以").removesuffix("之")
        if action := _action(before):
            name, obj = action
            events.append(_Event(text[before.rfind(name) : m.end()], name, m["side"], obj))
        else:
            events.append(_Event(m[0], event, m["side"], None))
    return _Time(tuple(dict.fromkeys(units)), tuple(dict.fromkeys(events)), monthly, visit)


_RESUME_REQUEST = re.compile(
    r"(?:断网|网络中断)(?:以|之)?后(?:怎么|如何|怎样|能否|能|可以)?(?:接着|继续|恢复|续)(?:接收|收取|收|传输|传|上传|下载|发送|发|下)(?:吗|呢)?[？?]?$"
)
_RESUME_RESULT = re.compile(
    r"(?:断点续[传收]|中断续传|恢复传输)(?:功能)?(?:实测|验证|测试)?[，,：: ]*"
    r"(?:重新联网|恢复网络|重新连接|网络恢复)(?:以|之)?后[，, ]?"
    r"(?:从[^。！？；;，,\n]{1,16})?(?:自动|接着|继续|恢复)?(?:接收|收取|传输|上传|下载|发送|续传)"
)
_INVALID_RESUME = re.compile(
    r"断网[以之]?前|网络中断[以之]?前|(?:重新联网|恢复网络|重新连接|网络恢复)[以之]?前|"
    r"不支持|未支持|无法|不是|未能|没能|不能|不再|尚未|取消|假设|不允许|从头|重新开始|[?？]|计划|拟于|预计"
)


def _resumption(query: str, sentence: str, timing: _Time) -> bool:
    # An interruption and the subsequent reconnection describe one resume
    # operation only if both the capability and the actual continuation are
    # explicit. Applying the same rule to normal offline use would invert it.
    if len(timing.events) != 1 or timing.events[0].name not in ("断网", "中断"):
        return False
    if not _RESUME_REQUEST.search(query) or _INVALID_RESUME.search(sentence):
        return False
    match = _RESUME_RESULT.search(sentence)
    if not match:
        return False
    if re.search(r"(?:收取?|接收|下载)(?:吗|呢)?[？?]?$", query):
        if not re.search(r"(?:接收|收取|下载)$", match[0]):
            return False
    if re.search(r"(?:上传|发送|发)(?:吗|呢)?[？?]?$", query):
        if not re.search(r"(?:上传|发送)$", match[0]):
            return False
    return replace(timing, events=()).fits(sentence)


def time_fits(query: str, sentence: str) -> bool:
    """Check explicit requested units and event order on a possible answer."""
    timing = _timing(query)
    if not timing.events and not timing.units and not timing.monthly:
        return True
    if _OUTLINE.search(sentence) and not (
        _INTERVAL.search(sentence)
        or _EVENT.search(sentence)
        or re.search(rf"{_COUNT}\s*(?:个?[年月日时点]|[：:]\d\d)", sentence)
    ):
        return True
    return timing.fits(sentence) or _resumption(query, sentence, timing)


_HAN = re.compile(r"[\u3400-\u9fff]+")
_INTRO = re.compile(
    r"^(?>请问|劳烦|麻烦|帮忙|帮我|能不能|能否|请|我|想|就|再|谁能|谁|有人|大家|给我|"
    r"一下|问问?|看看|看下|找找|找下|查查|查下|[查找看](?=一下)|说说|告诉|知道|了解|弄清楚|核对下?|复核下?|咨询)+"
)
_GLUE = re.compile(
    r"到底|大概|究竟|[那这](?:边|个|台|款|份|次|回|件|条|种)|时候|"
    r"还能不能|能不能|可不可以|是不是|有没有|会不会|是否|要是|如果|假如|遇到|"
    r"什么|哪[里儿个种道款]?|谁|为啥|啥|咋|怎么|为何|几[个张件次份]?|多久|何时|多少|"
    r"(?<![未无不])不(?=[?？]?$)|[呀啊吗呢]"
)
_META = re.compile(r"(?:[这那](?:条|件|个)|的)(?:说法|事情?|规定|解释|说明)[呢吗？?。\s]*$")
_PART = re.compile(
    r"(?>想|请|问|我|是|有|和|的|了|着|过|在|于|去|从|到|对|把|就|又|会|能|可以|要|来|也|还|说|得|很|才|可|让|为|当|时|跟|该|做|与|好)+"
)
_NEGATION = re.compile("不|未|禁止|没有|无法|无需|没法|拒绝|严禁|不得|不可")
_MODAL = re.compile(r"(.*?)(?:还?[能要想会来得可])(.)(?:到|掉|完|好)?")
_ASPECT = re.compile(r"(.*?)(.)(?:掉|完|好|过)")
_DIRECTED = re.compile(r"[\u3400-\u9fff]{2}([向被给](?!我|谁|哪|何|什么)[\u3400-\u9fff]{2})")
_SENTENCE_BREAK = re.compile(r"(?:[。！？!?；;\n]\s*|\.\s+)\S")
_MAX_RUN = 48


@dataclass(frozen=True, slots=True, repr=False)
class Probe:
    hints: tuple[str, ...]
    fixed: Plan
    runs: tuple[str, ...]
    timing: _Time
    constraints: tuple[re.Pattern, ...]
    required: Callable[..., str] | None
    indirect: bool
    price_claim: re.Pattern | None = None


def _hints(word: str) -> tuple[str, ...]:
    # In every permissible segmentation this non-particle must be part of a
    # span of at least two characters. One of the two neighbours must match.
    end = len(word)
    for pattern in (_MODAL, _ASPECT):
        if m := pattern.fullmatch(word):
            end = min(end, len(m[1]))
    if end >= 2:
        for i, ch in enumerate(word[:end]):
            if not _PART.fullmatch(ch) and ch != "以":
                return tuple(
                    dict.fromkeys(word[j : j + 2] for j in (i - 1, i) if 0 <= j < len(word) - 1)
                )
    return ()


# These prefixes address the reader interface. Do not strip a leading
# "确认" in a title, an assertion, or text inside quotation marks.
_REQUEST = re.compile(
    r"^(?:(?:可否|能否|能不能|可不可以|请问|请你|请|劳烦|麻烦|我想|想|帮我|帮忙|替我|给我)\s*)+"
    r"(?:(?:核对|复核|确认|核实|看看|查查|看|查|找找|找|询问)(?:一下|下|一眼)?\s*)?[,，]?\s*"
)
_FLOOR = re.compile(r"(?:是|在|位于)?(?:第?几|哪(?:一)?)[楼层](?:来着)?(?:啊|呀|呢)?[？?]?$")
_ON_FLOOR = re.compile(r"(?:地下|负|地上|第)?[零〇一二两三四五六七八九十百\d]+(?:楼|层)")


def _spoken(plan):
    text = _REQUEST.sub("", plan.query, count=1)
    if text == plan.query or not text or any(word not in text for word in plan.must):
        return plan
    if re.search(r"是否已?确认|确认(?:过|了|的|完)|确认书|确认单|确认函", plan.query):
        return plan
    core = analyze(text, anchors=plan.must)
    if core.clarify or core.intent in ("outline", "decision"):
        return plan
    return core


def probe(plan: Plan) -> Probe | None:
    """Compile once for a fallback search. Keep all hard limits in the original spelling."""
    if plan.clarify or plan.intent in ("outline", "decision") or len(plan.query) > 160:
        return None
    raw_query = plan.query
    plan = _spoken(plan)
    timing = _timing(plan.query)
    if plan.intent == "history" and not any(
        e.obj is not None or e.name in _INTRANSITIVE or "之前" in e.phrase or "以前" in e.phrase
        for e in timing.events
    ):
        return None
    if (
        not timing.monthly
        and not timing.events
        and not timing.units
        and not any(g and len(g[0]) >= 4 and _HAN.fullmatch(g[0]) for g in plan.groups)
    ):
        return None
    text = plan.query
    constraints = []
    for term in plan.must:
        if not term:
            return None
        # A bare number immediately before an unknown classifier cannot float
        # to a different value or unit elsewhere in the same sentence.
        if re.fullmatch(NUMBER_PATTERN, term) and (
            m := re.search(re.escape(term) + r"\s*([\u3400-\u9fff])", text)
        ):
            constraints.append(re.compile(r"(?<![\d.+−-])" + re.escape(term) + r"\s*" + m[1]))
            text = text.replace(m[0], " ", 1)
        else:
            text = text.replace(term, " ", 1)
    if floor := _FLOOR.search(text):
        text = text[: floor.start()]
        label = re.split(r"的|[\s，,。]", text)[-1].strip()
        if not label:
            return None
        # "阅览室器材库在二层" does not locate "阅览室".
        constraints.append(
            re.compile(re.escape(label) + r"\s*(?:在|位于|设于|搬到|设在|[:：])\s*" + _ON_FLOOR.pattern)
        )
    fixed = []
    indirect = False
    price_claim = None
    for event in timing.events:
        if event.phrase in text and (event.obj is not None or event.name in _INTRANSITIVE):
            fixed.append(event.alternatives)
            text = text.replace(event.phrase, " ", 1)
    for day in _WEEKDAY.finditer(text):
        days = ("日", "天") if day[1] in "日天" else (day[1],)
        fixed.append(tuple(prefix + d for prefix in ("周", "星期", "礼拜") for d in days))
        text = text.replace(day[0], " ", 1)
    if timing.monthly:
        fixed.append(_MONTH)
        text = _MONTHLY.sub(" ", text)
        text = re.sub(r"(?:能|要|得|会)?花(?=多少钱)", " ", text)
    if (
        _LENGTH.search(text)
        and (d := _DURATION.search(text))
        and d[0] in ("历时", "时长", "用时", "耗时", "持续时间")
    ):
        fixed.append(("历时", "时长", "用时", "耗时", "持续"))
        text = text.replace(d[0], " ", 1)
    for group in plan.groups:
        if not group or not group[0]:
            return None
        head = group[0]
        if timing.monthly and (head in _MONTH or price_phrase(group) or head in _ALIASES["月费"]):
            text = text.replace(head, " ", 1)
            continue
        if needs_predicate(head) or len(group) > 1 or not _HAN.fullmatch(head):
            if head == "多少钱" and price_phrase(group):
                constraints.append(_CURRENCY)
                # A currency elsewhere in the sentence is only a lead.
                label = re.search(
                    r"[\u3400-\u9fff]费|租金|押金|票价|价格|单价|售价|定价|价钱|总价", plan.query
                )
                if label:
                    price_claim = re.compile(
                        re.escape(label[0])
                        + r"\s*(?:是|为|[:：])?\s*(?:每[人次份]|每个)?\s*"
                        + _CURRENCY.pattern
                    )
                else:
                    indirect = True
            else:
                fixed.append(group)
            text = text.replace(head, " ", 1)
    # First let the planner consume any known composite action in full.
    # The unabridged before/after relation is still required by timing.fits.
    for event in timing.events:
        if event.obj is None:
            text = text.replace(event.phrase, event.name + " ", 1)
    text = _SCALE.sub(" ", _INTRO.sub("", text.strip()))
    if timing.events:
        text = re.sub(r"[以之][前后]", " ", text)
    text, meta = _META.subn(" ", text)
    text = _GLUE.sub(" ", text)
    # Never salvage a phrase with an unbound negative, model, or number.
    if _NEGATION.search(text) or re.search(r"[a-zA-Z\d]", text):
        return None
    runs = tuple(w for w in _HAN.findall(text) if not _PART.fullmatch(w))
    if not runs and not (fixed and (timing.monthly or timing.visit)):
        return None
    if plan.must:
        hints = prefixes(plan)
    elif runs:
        hints = min((b for w in runs if (b := _hints(w))), key=len, default=())
    else:
        # A weekday with access information or a monthly rate can identify
        # leads, but neither tells us which venue or product the user meant.
        hints = fixed[0]
        indirect = True
    if not hints:
        return None
    # The planner can append proof conditions, e.g. a particular kind of
    # annotation in addition to the more general citation action.
    _, proof = evidence_plans(plan)
    original = replace(plan, query=raw_query, groups=(*fixed, *proof.groups[len(plan.groups) :]))
    # matcher also accepts a verbatim query. Disable that path for proof.
    required = matcher(replace(original, query="")) if original.groups or plan.must else None
    return Probe(
        hints, original, runs, timing, tuple(constraints), required, indirect or bool(meta), price_claim
    )


def _cover(word: str, sentence: str) -> tuple[str, ...] | None:
    if not word:
        return ()
    if word in sentence:
        return (word,)
    if len(word) > _MAX_RUN:
        return None
    if any(ch not in sentence and ch != "以" and not _PART.fullmatch(ch) for ch in word):
        return None
    # Best complete path to each offset, prioritising more covered characters,
    # then fewer cuts. Never trim an arbitrary gap to reach a later match.
    best = {0: (0, 0, ())}
    for i in range(len(word)):
        if i not in best:
            continue
        covered, score, path = best[i]
        for j in range(i + 1, len(word) + 1):
            term = word[i:j]
            if _PART.fullmatch(term):
                candidate = best[i]
            elif j == i + 1:
                continue
            elif term not in sentence:
                break
            else:
                candidate = (covered + len(term), score - 1, path + (term,))
            if j not in best or candidate[:2] > best[j][:2]:
                best[j] = candidate
    return best[len(word)][2] if len(word) in best else None


def _weak(word: str, sentence: str) -> tuple[str, ...] | None:
    # Only aspect or modality can be unexpressed. The verb itself is required.
    for pattern in (_MODAL, _ASPECT):
        if (m := pattern.fullmatch(word)) and m[2] in sentence:
            if (prefix := _cover(m[1], sentence)) is not None:
                return prefix + (m[2],)
    return None


def _coherent(probe: Probe, sentence: str, terms: tuple[str, ...]) -> bool:
    if len(terms) > 1 and len(terms[0]) < 4 and terms[0] + terms[1] in probe.runs[0]:
        if not any(terms[0] + join + terms[1][:2] in sentence for join in ("", "的")):
            return False
    if any(m[1] not in sentence for m in _DIRECTED.finditer(probe.fixed.query)):
        return False
    parts = _CLAUSES.split(sentence)
    if len(parts) == 1 or not probe.required:
        return True
    for i, clause in enumerate(parts):
        if not probe.required(title="", body=clause):
            continue
        if all(t in clause for t in terms):
            return True
        # A heading may identify the subject, never supply a second claim.
        if (
            i == 1
            and not re.search(r"\d", parts[0])
            and all(t in parts[0] or t in clause for t in terms)
        ):
            if any(t in clause for t in terms) or any(
                clause.startswith(g[0]) for g in probe.fixed.groups
            ):
                return True
    return False


def bind(probe: Probe, sentence: str) -> tuple[Plan, bool] | None:
    """Return the local reading and whether it is only an indirect lead."""
    if not sentence or len(sentence) > 320 or _SENTENCE_BREAK.search(sentence):
        return None
    if probe.required and not probe.required(title="", body=sentence):
        return None
    if not probe.timing.fits(sentence) or any(not rx.search(sentence) for rx in probe.constraints):
        return None
    indirect = probe.indirect or (
        probe.price_claim is not None and not probe.price_claim.search(sentence)
    )
    words = []
    for run in probe.runs:
        found = _cover(run, sentence)
        if found is None:
            found = _weak(run, sentence)
            if found is None:
                return None
            indirect = True
        words.extend(found)
    terms = tuple(dict.fromkeys(words))
    if not probe.required and sum(map(len, terms)) < 4:
        return None
    if not _coherent(probe, sentence, terms):
        return None
    if any(needs_predicate(w) and not literal_match(w, sentence) for w in terms):
        return None
    groups = probe.fixed.groups + tuple((w,) for w in terms)
    if not local_evidence(groups + tuple((w,) for w in probe.fixed.must), sentence):
        return None
    return replace(probe.fixed, groups=groups), indirect
