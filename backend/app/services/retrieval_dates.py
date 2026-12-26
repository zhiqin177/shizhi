"""Bind calendar dates to the requested event before accepting a passage."""

import re
from dataclasses import replace
from datetime import date

from app.services.retrieval_types import Plan

_FIELD = re.compile(
    r"(?P<field>报名截止|截止报名|截止|到期|有效期至)"
    r"(?:日期|时间|日)?(?:是|为|在)?(?:什么时候|何时|哪天|哪一天|几月几[日号]|什么时间)?(?:呢|吗)?$"
)
_WHEN = re.compile(r"(?:何时|什么时候|哪天|哪一天|几月几[日号])$")
_NUM = r"(?:[0-9]{1,2}|[一二三四五六七八九]|[二三]?十[一二三四五六七八九]?)"
_MONTH_HINT = re.compile(rf"\s+({_NUM})月[?？。]?\s*$")
_DATE = re.compile(
    rf"(?:(?P<year>[零〇一二三四五六七八九0-9]{{4}})年)?(?P<month>{_NUM})月(?P<day>{_NUM})[日号]"
    r"|(?P<y>[0-9]{4})(?P<sep>[-/.])(?P<m>[0-9]{1,2})(?P=sep)(?P<d>[0-9]{1,2})"
)
_DIGITS = str.maketrans("零〇一二三四五六七八九", "00123456789")
_REVOKED = re.compile(
    r"^(?:但|不过|然而|现)?(?:该|此|上述|原|该项)?(?:截止日期|截止日|到期日|到期时间|日期|时间|安排|通知)?"
    r"(?:现已|已经|已|现|均已|暂)?(?:前提是|只有|除非|未确认|待定|待确认|仅限|仅适用|只限|作废|撤销|取消|失效|过期|更正|改为|改至|调整为|延至|顺延|推迟|延期|不再适用|不再有效|有误)"
)
_UNSAFE = re.compile(
    r"如果|若|假如|除非|前提是|必须先|只有|原定|去年|上年度|并非|尚未|未定|待定|未确认|待确认|不实|不准确|有误|"
    r"作废|取消(?!自动续费)|撤销|不再有效|仍需|待核实|以.*为准|尚待|仅限|只限|仅适用|不适用|未填写|前后|[?？]"
)


def requested(plan: Plan) -> tuple[str, str] | None:
    if plan.intent not in ("fact", "lookup"):
        return None
    query = plan.query
    if "截止" not in query and "到期" not in query and "有效期" not in query:
        return None
    q = "".join(_MONTH_HINT.sub("", query).split()).rstrip("。?？!")
    match = _FIELD.search(q)
    if not match:
        return None
    subject = _WHEN.sub("", q[: match.start()]).removesuffix("的")
    # Requests about a change need the existing direction and title checks.
    if re.search(r"推迟|延期|改期|改动|调整|更改|变更", subject):
        return None
    subject = re.sub(r"^(?:请问|帮我查一下|请查|查询|请告诉我)", "", subject)
    field = match["field"]
    if field == "截止" and subject.endswith("报名"):
        subject, field = subject[:-2], "报名截止"
    if field in ("截止报名", "报名截止"):
        field = "报名截止"
    if field == "有效期至":
        field = "到期"
    return subject, field


def _number(text: str) -> int:
    chars = text.translate(_DIGITS)
    if "十" not in chars:
        return int(chars)
    tens, ones = chars.split("十")
    return 10 * int(tens or "1") + int(ones or "0")


def month_matches(query: str, text: str) -> bool:
    """A trailing keyword narrows the event date, never an unrelated date."""
    hint = _MONTH_HINT.search(query)
    if not hint:
        return True
    values = list(_DATE.finditer("".join(text.split())))
    if len(values) != 1:
        return False
    value = _as_date(values[0])
    return bool(value and value.month == _number(hint[1]))


def _as_date(match: re.Match[str]) -> date | None:
    try:
        # A missing year allows Feb 29 but never a nonexistent month/day.
        return date(
            _number(match["year"] or match["y"] or "2000"),
            _number(match["month"] or match["m"]),
            _number(match["day"] or match["d"]),
        )
    except ValueError:
        return None


_EVENTS = {
    "报名截止": r"(?:报名截止|截止报名)",
    "到期": r"(?:到期|有效期[至到])",
    "截止": r"截止",
}
_SUFFIX = r"(?:日期|时间|日)?(?:已确认(?:为|是)|定为|仍为|仍是|为|是|在|至|到|[:：])?"
_LEADING = {key: re.compile(rf"的?{event}{_SUFFIX}") for key, event in _EVENTS.items()}
_INVERTED = {"报名截止": ("报名", "截止"), "截止": ("", "截止"), "到期": ("", "到期")}
_TIME = re.compile(
    rf"(?:(?:早上|上午|中午|下午|晚上)?(?P<h>{_NUM})点(?:(?P<m>[零一二三四五六七八九十0-9]{{1,3}})分|半)?|"
    r"(?:[01]?\d|2[0-3])[:：][0-5]\d)"
)
_CHANGE = re.compile(
    r"^(?:(?:延期|变更|改期)(?:已生效|已确认|已获批)|(?:系统)?已完成(?:补偿|延期|变更))$"
)


def _clock(s: str) -> bool:
    if not s:
        return True
    time = _TIME.fullmatch(s)
    if not time:
        return False
    if not time["h"]:
        return True
    try:
        return _number(time["h"]) < 24 and _number(time["m"] or "0") < 60
    except ValueError:
        return False


_INTERVAL = {
    "报名截止": re.compile(r"的?报名(?:时间|日期|期间)(?:为|是|从|自|[:：])?(?:今年)?"),
    "到期": re.compile(r"的?有效期(?:为|是|从|自|[:：])?(?:今年)?"),
}


_REVISION = re.compile(
    r"(?:现|目前)?(?:已|已经)?(?P<verb>改为|改至|调整为|变更为|延至|提前至|推迟至|顺延至)"
)
_PAIR_LABEL = re.compile(r"的?报名(?:和|与|及)[\w·-]{0,18}(?:申请|登记|报名|缴费|提交)分别(?:于|在)?")
_RELATIVE = re.compile(
    r"(?:本月[底末]|本?年底|本?月初|[今明]天|[今明]日|(?:周|星期)[一二三四五六日天])"
)


def _direction(start: re.Match[str], end: re.Match[str], verb: str) -> bool:
    old, new = _as_date(start), _as_date(end)
    if old is None or new is None:
        return False
    if bool(start["y"] or start["year"]) != bool(end["y"] or end["year"]):
        return False
    if verb in ("延至", "推迟至", "顺延至"):
        return new > old
    if verb == "提前至":
        return new < old
    return True


def _correction(field: str, claim: str, later: str) -> bool:
    revised = _REVISION.match(later)
    first = _DATE.search(claim)
    if not revised or not first or not _assertion(field, claim):
        return False
    second = _DATE.fullmatch(later[revised.end() :])
    return bool(second and _direction(first, second, revised["verb"]))


def attach_correction(target: tuple[str, str], text: str, following: str) -> int:
    """Return the exact length of an adjacent, unqualified correction, or zero."""
    subject, field = target
    if not subject or not text.startswith(subject):
        return 0
    next_line = re.match(r"\s{0,4}([^。；！？;!?\r\n]{1,64})(?:[。；！;!]|$)", following)
    if next_line and _correction(field, text[len(subject) :].rstrip("。；！;!"), next_line[1]):
        return next_line.end()
    return 0


def _pair(field: str, claim: str, start: re.Match[str], end: re.Match[str]) -> bool:
    old, new = _as_date(start), _as_date(end)
    if old is None or new is None:
        return False
    prefix, link = claim[: start.start()], claim[start.end() : end.start()]
    tail = claim[end.end() :]
    if tail == "截止":
        return (
            field == "报名截止" and link in ("和", "与", "、") and bool(_PAIR_LABEL.fullmatch(prefix))
        )
    if not _clock(tail):
        return False
    if link in ("至", "到", "起至", "—", "～", "~"):
        interval = _INTERVAL.get(field)
        if not interval or not interval.fullmatch(prefix):
            return False
        if bool(start["y"] or start["year"]) != bool(end["y"] or end["year"]):
            return False
        return old <= new
    if change := _REVISION.fullmatch(link):
        return bool(
            re.fullmatch(rf"的?{_EVENTS[field]}(?:日|日期|时间)?已(?:从|由)", prefix)
            and _direction(start, end, change["verb"])
        )
    return False


def _assertion(field: str, claim: str) -> bool:
    before, after = _INVERTED[field]
    matches = list(_DATE.finditer(claim))
    if len(matches) == 2:
        return _pair(field, claim, *matches)
    if len(matches) != 1 or not _as_date(matches[0]):
        return False
    value = matches[0]
    prefix, end = claim[: value.start()], claim[value.end() :]
    if _LEADING[field].fullmatch(prefix) and _clock(end):
        return True
    if (
        field == "报名截止"
        and end == "截止"
        and re.fullmatch(
            r"的?报名(?:和|与|及)[\w·-]{0,18}(?:申请|登记|报名|缴费|提交)(?:均|都|一并|同时)(?:于|在)?",
            prefix,
        )
    ):
        return True
    if prefix in (before, before + "于", before + "在") and end == after:
        return True
    return False


_ACTIVITY = re.compile(
    r"(?:退款|入场|入学|退费|摊位|补助|补贴|资助|资格|参赛)申请$|(?:材料|资料|稿件|作品|文稿|申请)提交$"
)
_OPEN = re.compile(r"(?:时间)?(?:已经|已|仍)?(?:确定|确认|开放|开始|可提交|可办理|可申请|受理中)$")


def recall_groups(plan: Plan) -> Plan:
    """Clues only. Do not drop names, actions, exact words or version anchors."""
    target = requested(plan)
    if not target or plan.must or not plan.groups:
        return plan
    subject, field = target
    groups = list(plan.groups)
    if field == "到期" and groups[-1] == ("到期",):
        groups[-1] = ("到期", "有效期至", "有效期到", "有效期为")
    elif field == "报名截止" and len(subject) >= 2:
        if groups == [(subject + "报名",), ("截止",)]:
            groups = [(subject,), ("报名",), ("截止", "报名时间", "报名日期", "报名期间")]
        elif groups[-1] == ("截止报名",):
            groups[-1] = ("截止报名", "报名截止", "报名时间", "报名日期", "报名期间")
    elif field == "截止" and (action := _ACTIVITY.search(subject)):
        # e.g. an event title and its submission object can be separated
        # by a channel in the source. Keep both required, in addition to the verb.
        topic = subject[: action.start()]
        if len(topic) >= 2 and groups[0] == (topic + action[0][:-2],):
            groups[:1] = [(topic,), (action[0][:-2],)]
    if tuple(groups) == plan.groups:
        return plan
    return replace(plan, groups=tuple(groups))


def _continued(subject: str, field: str, clauses: list[str]) -> bool:
    """A bare deadline can continue an adjacent, explicitly named activity."""
    if field == "报名截止":
        lead = subject + "报名"
        return (
            len(clauses) > 1
            and clauses[0].startswith(lead)
            and bool(_OPEN.fullmatch(clauses[0][len(lead) :]))
            and _assertion("截止", clauses[1])
        )
    if field != "截止" or not (m := _ACTIVITY.search(subject)):
        return False
    topic, action = subject[: m.start()], m[0]
    if len(topic) < 2 or not clauses[0].startswith(topic):
        return False
    if len(clauses) == 2 and re.fullmatch(
        r"不再接受(?:纸质|线下|线上|电子)(?:材料|资料|作品|稿件|文稿|申请)", clauses[0][len(topic) :]
    ):
        channel = re.match(r"(?:线上|线下|纸质|电子)", clauses[1])
        return bool(
            channel
            and clauses[1][channel.end() :].startswith(action)
            and _assertion("截止", clauses[1][channel.end() + len(action) :])
        )
    if len(clauses) != 3 or not re.fullmatch(
        r"(?:报名|申请|提交)已(?:截止|结束)", clauses[0][len(topic) :]
    ):
        return False
    active = re.sub(r"^(?:但|而|不过)", "", clauses[1])
    return (
        active.startswith(action)
        and bool(_OPEN.fullmatch(active[len(action) :]))
        and _assertion("截止", clauses[2].removeprefix("受理"))
    )


def classify(
    target: tuple[str, str], text: str, following: str, *, lead: str = "", decided: bool = False
) -> bool | None:
    """Calendar statements need a specific event. Keep existing weekday/duration checks."""
    subject, field = target
    compact = "".join(text.split())
    next_line = "".join(following[:96].split()).lstrip("。！？.")
    if _REVOKED.match(next_line) or re.match(
        r"^(?:[\w·-]{1,20})?(?:到期|截止)(?:日期|时间|日)?(?:已经|已)?(?:更正|改为|作废|推迟|延期|取消)",
        next_line,
    ):
        return False
    if re.match(r"^(?:如果|若|仅限|只限|前提是|仅适用|仅对|旧版|旧稿|原计划|草案|假设)", lead):
        return False
    if decided:
        return True
    if not _DATE.search(compact):
        # Counts, reminders, fees and waiting periods cannot prove a calendar date.
        if not _RELATIVE.search(compact) or _UNSAFE.search(compact):
            return False
        return None
    if not subject:
        return False
    clauses = [c for c in re.split(r"[。！,，；;]", compact) if c]
    # An explicitly superseded value is not a second active expiry. The
    # correction must be adjacent, unconditional and have the same owner.
    if (
        len(clauses) == 3
        and clauses[0].startswith(subject + "原定")
        and _assertion(field, clauses[0][len(subject) + 2 :])
        and _CHANGE.fullmatch(clauses[1])
        and clauses[2].startswith(("新的", "现"))
    ):
        return _assertion(field, re.sub(r"^(?:新的|现)", "", clauses[2]))
    if _UNSAFE.search(compact):
        return False
    if len(clauses) > 1 and any(_REVISION.match(c) for c in clauses[1:]):
        return (
            len(clauses) == 2
            and clauses[0].startswith(subject)
            and _correction(field, clauses[0][len(subject) :], clauses[1])
        )
    if lead and channel_context(target, lead, text):
        return len(re.findall(_EVENTS[field], compact)) == 1 and _assertion(field, clauses[0][2:])
    if _continued(subject, field, clauses):
        return True
    if len(re.findall(_EVENTS[field], compact)) > 1:
        return False
    for clause in clauses:
        if clause.startswith(subject) and _assertion(field, clause[len(subject) :]):
            return True
    return False


def confirmed_decision(target: tuple[str, str], text: str) -> bool:
    """An explicit decision on a motion is distinct from the motion itself."""
    subject, field = target
    if not subject or not text.startswith(subject + "原定"):
        return False
    clauses = re.split(r"[,，]", text.rstrip("。！. "))
    if len(clauses) != 3 or not _assertion(field, clauses[0][len(subject) + 2 :]):
        return False
    motion = _DATE.search(clauses[1])
    if (
        not motion
        or not _as_date(motion)
        or clauses[1][: motion.start()] not in ("延期至", "改至", "延至", "推迟至")
    ):
        return False
    verdict = re.fullmatch(r"的(?:申请|提议|提案)(未获|已获)(?:通过|批准)", clauses[1][motion.end() :])
    if not verdict:
        return False
    if verdict[1] == "未获":
        return bool(re.fullmatch(r"原(?:安排|日期|时间)(?:继续|仍然|仍)有效", clauses[2]))
    return bool(re.fullmatch(r"原(?:安排|日期|时间)(?:不再有效|作废)", clauses[2]))


def channel_context(target: tuple[str, str], lead: str, text: str) -> bool:
    """The first sentence names the event and explicitly excludes the other channel."""
    subject, field = target
    if not subject or field != "报名截止" or not lead.startswith(subject):
        return False
    excluded = re.fullmatch(r"不(?:再)?接受(现场|线下|线上|网上)报名[。！]?", lead[len(subject) :])
    actual = re.match(r"(现场|线下|线上|网上)报名", text)
    return bool(
        excluded and actual and (excluded[1] in ("线上", "网上")) != (actual[1] in ("线上", "网上"))
    )
