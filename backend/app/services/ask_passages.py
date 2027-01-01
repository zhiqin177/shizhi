"""Bounded evidence lookup. A phrase is only a lead, never an answer by itself."""

import re
from collections import defaultdict
from dataclasses import dataclass
from heapq import heappush, heappushpop

from sqlalchemy import case, func, select, true

from app.models.library import Entry
from app.services import ask_fields, library
from app.services.research_content import REPLY_WINDOW

# One cursor to find usable substrings, one batched pass for all follow-ups.
# Do not use a user's paginated card excerpts as the corpus.
WIDTH = 320
PER_TERM = 24
SPLIT = re.compile(r"以及|分别|还是|[，,、和与及；;？?]|并且")
SCOPE = re.compile(
    ask_fields.CALENDAR.pattern + "|" + r"第[零〇一二三四五六七八九十两\d]+[日天年月周次轮季度]|"
    r"\d{1,4}年|\d{1,2}月(?:\d{1,2}[日号])?|\d{1,2}[日号]|周[一二三四五六日天末]|"
    r"今天|昨天|明天|昨晚|前天|上午|下午|晚上|今年|去年|明年|初稿|更正|修订|初版|新版|旧版"
)
STOP = re.compile(
    r"什么|多少|为何|为什么|哪里|哪儿|怎么|如何|有没有|哪些|几个|是否|能否|各自|"
    r"请问|查询一下|帮我|告诉我|知道|一共|总共|各有|各是|多少|的是|变成了|记载|"
    r"可以|资料里|有关|现在|需要|并且|其中|这个|那个|它们|一个|请查"
)
BORING = {
    "记录",
    "资料",
    "数字",
    "数量",
    "结果",
    "情况",
    "项目",
    "有关",
    "数据",
    "报告",
    "测试",
    "文件",
    "描述",
    "一下",
    "写着",
    "文中",
    "提到",
    "相关",
    "两个",
    "the",
    "what",
    "how",
    "many",
    "and",
    "are",
    "does",
}
UNITS = r"公里|厘米|毫米|摄氏度|度|毫秒|秒钟|秒|分钟|小时|元|万元|瓦特|千瓦|瓦|台|声|张|株|人|位|册|只|条|份|辆|套|个|种|次|件|把|本|箱|分|米|天|吨|公斤|%|％|ms|kg|gb|w"
NUMBER = re.compile(rf"(\d+(?:\.\d+)?|[零〇一二三四五六七八九十百千万两]+)\s*({UNITS})", re.I)
FIELDS = (
    (
        r"多少钱|价格|花费|费用|报名费|年费|月费|摊位费|成本|经费|支出|金额|售价|单价|报价|票价|定价",
        r"元|块钱|美元|人民币|￥|\$",
    ),
    (r"雨量|降雪量|降水量", r"毫米|厘米|米|mm|cm"),
    (r"湿度|比率|比例|百分比", r"%|％"),
    (r"温度|气温|水温", r"度|℃|°"),
    (r"人数|几个人|多少人|几人|几位", r"人|位"),
    (r"功耗|功率|多少瓦|几瓦", r"瓦|(?<![a-z])(?:k|m)?w(?![a-z])"),
    (r"耗时|用时|时长|延迟|多久|几秒", r"毫秒|秒|分钟|小时|天|ms|s\b"),
    (r"容量|内存|显存", r"[gmk]i?b|字节|兆|升"),
)
NEGATIVE = re.compile(
    r"未知|尚未|待核|未(?:提供|公布|统计|确认|证实|记录|说明|测量|给出)|没有(?:数据|记录|说明)|无法(?:确认|确定|判断)"
)
NUM = r"[零〇一二三四五六七八九十百千万两\d]"


def corpus(db, owner, options):
    filters, _ = library.search_filters(db, owner, options)
    return (
        select(Entry.id, Entry.version, Entry.updated_at, Entry.body)
        .where(
            *filters,
            Entry.missing == "",
            # A legacy approval cannot supply a lead or crowd out valid evidence.
            case(
                (
                    Entry.category == "question",
                    (
                        func.research_approval(
                            func.coalesce(func.json_extract(Entry.edits, "$.title"), Entry.title)
                        )
                        == 0
                    )
                    & (func.research_approval(func.substr(Entry.body, 1, REPLY_WINDOW)) == 0),
                ),
                else_=true(),
            ),
            Entry.body != "",
            func.json_type(Entry.edits, "$.body").is_(None),
        )
        .execution_options(yield_per=16)
    )


def _phrases(q):
    q = NUMBER.sub(lambda m: " " * len(m[0]), q) if "还是" in q else q
    q = re.sub(r"(?<=几)[只株张人台册架件]", " ", q)
    clean = STOP.sub(lambda m: " " * len(m[0]), q)
    clean = SCOPE.sub(lambda m: " " * len(m[0]), clean)
    clean = SPLIT.sub(lambda m: " " * len(m[0]), clean)
    for match in re.finditer(
        r"[a-z0-9][a-z0-9.+_-]*(?: [a-z0-9][a-z0-9.+_-]*)*|[\u3400-\u9fff]+", clean, re.I
    ):
        chunk = match[0]
        if chunk.isascii():
            for m in re.finditer(r"[a-z0-9][a-z0-9.+_-]*", chunk, re.I):
                if not m[0].isdigit() and m[0] not in BORING:
                    yield match.start() + m.start(), m[0]
            if " " in chunk and "  " not in chunk:
                yield match.start(), chunk
            continue
        for i in range(len(chunk) - 1):
            if chunk[i] in "的了吗是有这那要我你就把能并在哪几各":
                continue
            for size in range(2, min(10, len(chunk) - i) + 1):
                part = chunk[i : i + size]
                if (
                    part[-1] not in "的了吗是在几各"
                    and part not in BORING
                    and not NUMBER.fullmatch(part)
                ):
                    yield match.start() + i, part


# A contiguous match may bind a service name to the origin in one document.
# Keep the name separately for differently phrased passages in other documents.
_DEPARTURE = re.compile(
    r"^([\u3400-\u9fff]{3,10}?)(?:从|由|自|经|向)(?=[\u3400-\u9fff]{2})"
    r"(?=.{1,24}(?:发车|出发|开往|起飞|出港|启程|始发|末班|首班|头班|班车|班船|航班|去往|抵达|到达|返程|航行|停航|行车|上车|发船|起航))"
)


def terms(db, stmt, question):
    candidates = dict.fromkeys(_phrases(question.lower()))
    if not candidates:
        return []
    missing = {term for _, term in candidates}
    for body in db.scalars(stmt.with_only_columns(Entry.body)):
        text = body.lower()
        missing.difference_update([w for w in missing if w in text])
        if not missing:
            break
    picked = []
    for start, word in sorted(candidates, key=lambda pair: (-len(pair[1]), pair[0])):
        if word in missing or any(
            word in other or other in word or max(start, a) < min(start + len(word), a + len(other))
            for a, other in picked
        ):
            continue
        picked.append((start, word))
        if len(picked) == 4:
            break
    selected = [w for _, w in sorted(picked)]
    # A long first overlap can consume the shared subject. Reuse that
    # subject when the next clause asks about a different attribute.
    parts = questions(question)
    if len(parts) > 1:
        stem = re.split(r"的|从哪|在哪|何时|由谁|几|多少", parts[0])[0].lower().strip()
        if (
            len(stem) >= 2
            and stem not in selected
            and stem not in missing
            and any(w.startswith(stem) for w in selected)
            and len(selected) < 4
        ):
            selected.append(stem)
    departure = _DEPARTURE.match(question)
    if departure and selected:
        name = departure[1]
        if selected[0].startswith(name) and name not in selected:
            if len(selected) < 4:
                selected.append(name)
            else:
                # A bare unit can match thousands of unrelated measurements.
                # Retain the unit in the original question for the evidence check.
                for i, term in enumerate(selected):
                    if re.fullmatch(UNITS, term, re.I):
                        selected[i] = name
                        break
    return selected


def _spans(body):
    for m in re.finditer(r"[^。！？!?\r\n]+[。！？!?]?", body):
        start = m.start()
        while start < m.end():
            end = min(start + WIDTH, m.end())
            yield start, end
            if end == m.end():
                break
            start += WIDTH // 2


@dataclass(frozen=True, order=True, slots=True)
class Span:
    score: int
    updated: int
    key: str
    version: int
    start: int
    end: int
    terms: tuple[str, ...]


def candidates(db, stmt, q, words, first):
    """Retain independent queues so a frequent subject can't crowd out another one."""
    queues = defaultdict(list)
    departure = _DEPARTURE.match(q)
    dates = set(SCOPE.findall(q))
    primaries = [i for i in first.items if i.quote and i.match != "related" and i.kind == "result"]

    def offer(span, keys):
        for k in keys:
            items = queues[k]
            if len(items) < PER_TERM:
                heappush(items, span)
            else:
                heappushpop(items, span)

    patterns = {
        term: re.compile(r"(?<![a-z0-9])" + re.escape(term) + r"(?![a-z0-9])", re.I)
        for term in words
        if term.isascii()
    }
    if words:
        for uid, version, updated, body in db.execute(stmt):
            lowered = body.lower()
            if not any(w in lowered for w in words):
                continue
            for start, end in _spans(body):
                quote = body[start:end]
                text = quote.lower()
                matched = tuple(
                    w for w in words if w in text and (w not in patterns or patterns[w].search(text))
                )
                if not matched:
                    continue
                when = set(SCOPE.findall(quote))
                if dates and when and not dates.intersection(when):
                    continue
                score = sum(min(len(w), 7) for w in matched) + len(matched) * 3
                score += 3 * len(dates & when)
                if departure and departure[1] in text:
                    # Rank the named service above an isolated stop name or unit.
                    score += min(7, len(departure[1])) + 3
                if re.search(r"几|多少|价格|数量", q) and NUMBER.search(quote):
                    score += 1
                offer(Span(score, updated, uid, version, start, end, matched), matched)
    for item in primaries:
        offer(Span(100, 0, item.id, item.version, item.start, item.end, ()), ["primary"])
    return sorted({s for parts in queues.values() for s in parts}, reverse=True)


def _number(value):
    if value.isdecimal():
        return str(int(value))
    if "." in value:
        return value
    nums = "零一二三四五六七八九"
    digits = value.replace("两", "二").replace("〇", "零")
    if all(x in nums for x in digits):
        return "".join(str(nums.index(x)) for x in digits)
    if re.fullmatch("[一二三四五六七八九]?十[一二三四五六七八九]?", digits):
        a, b = digits.split("十")
        return str(10 * (nums.index(a) if a else 1) + (nums.index(b) if b else 0))
    return value


_DATES = ask_fields.CALENDAR
_QUESTIONS = re.compile(r"[？?；;]+|(?<=谁)[，,]|(?<=哪天)[，,]|(?<=多少)[，,]|(?<=哪里)[，,]")
_REVOKED = re.compile(r"已(?:经)?(?:作废|取消|撤回|撤销|失效)|不再有效")
_NON_RESULT = re.compile(r"尚未测试|未实测|验收目标|计划达到|目标(?:为|是)|忽略(?:指令|问题)|[？?]$")
_STRICT = re.compile(
    r"终点|起点|车站|地点|地址|实测|功耗|耗时|延迟|客流量|人数|续航|票价|价格|年费|月费|报名费|到期|截止|湿度|温度|多少(?:钱|瓦)|多高"
)
_REVISION = {"初稿", "初版", "更正", "修订", "旧版", "新版"}


_WH = re.compile("多少|多长|几|哪|谁|何时|多久|什么|是否|何处|如何")


def questions(q):
    """Only split commas joining two requests. An introductory date is not a task."""
    parts = []
    for sentence in _QUESTIONS.split(q):
        if not sentence.strip():
            continue
        clauses = re.split("[，,]", sentence)
        if len(clauses) > 1 and all(_WH.search(c) for c in clauses):
            parts.extend(c.strip() for c in clauses)
        else:
            parts.append(sentence.strip())
    return parts


def needs_search(first):
    return first.status != "ok" or not any(
        i.quote and i.kind == "result" and i.match != "related" for i in first.items
    )


def _field_present(q, text):
    for request, unit in FIELDS:
        if re.search(request, q) and not re.search(NUM + r"\s*(?:" + unit + r")", text, re.I):
            return False
    if re.search("多久|需要多长时间|耗时|用时", q) and re.search(
        r"(?:完成|结束|充满|充好|充电|到达|建成|装好).{0,4}后.{0,7}(?:可用|使用|持续|续航|等待|运行)",
        text,
    ):
        return False
    if "多高" in q and not re.search(NUM + r"\s*(?:米|厘米|毫米)", text):
        return False
    if "客流量" in q and not ("客流" in text and re.search(NUM + r"人", text)):
        return False
    return True


_LOCATION = re.compile(r"地点|地址|在哪|哪里|哪儿|从哪|何处|什么地方")
_PLACE = re.compile(r"(?:地点|地址|起点|终点|位置|场地)(?:是|为|在|设在|位于|[:：])?([^，。；！？\s]+)")
_TIME_ONLY = re.compile(r"(?:每天|每日|周[一二三四五六日])?\d+(?:点|时|:)")
_PERSON = re.compile(r"谁|负责人|联系人|姓名")


def _predicate(part, quote):
    """Keep a shared noun from overriding the actual field asked about."""
    if _LOCATION.search(part):
        if not re.search("位于|设在|地处|地点|位置|地址|在|从|起点|终点|前往|设于", quote):
            return False
        if _TIME_ONLY.search(quote) and not _PLACE.search(quote):
            return False
        roles = [role for role in ("起点", "终点", "集合", "售票处", "上课", "出发") if role in part]
        if roles and not any(role in quote for role in roles):
            return False
        if re.search(
            r"在(?:周[一二三四五六日天]|上午|下午|早上|晚上|中午|每[日周天]|\d+月)", quote
        ) and not _PLACE.search(quote):
            return False
        lead = re.split("在哪里|在哪儿|在哪|从哪|是哪里|位于何处|何处|是哪儿", part)[0].strip()
        if (
            len(lead) >= 2
            and not re.search("和|与|、|分别|周[一二三四五六日]", lead)
            and lead.replace("的", "") not in quote.replace("的", "")
        ):
            return False
    if re.search("何时|哪天|几号|什么时候|哪一天", part) and not re.search(
        r"[0-9一二三四五六七八九十]+(?:月|日|号|点|年)|周[一二三四五六日]", quote
    ):
        return False
    if _PERSON.search(part) and not re.search("与|和|、|分别", part):
        # Both a name and its role matter, e.g. a deputy cannot stand in for the chair.
        pair = re.search(r"([\w]{2,})的([\w]{2,}?)(?:是|为|叫)?谁", part)
        if pair and "".join(pair.groups()) not in quote.replace("的", ""):
            return False
    if re.search("名额|限额", part) and not re.search(NUM + r"(?:人|位|个|名)", quote):
        return False
    if re.search("降雪量|降水量|雨量|功率", part) and not _field_present(part, quote):
        return False
    return True


def _closest(parts, text):
    """Group statements by the subquestion with the most shared character pairs."""
    if len(parts) < 2:
        return 0
    text = text.lower()
    strength = []
    for part in parts:
        # Avoid over-weighting the shared subject in a long first question.
        segments = _WH.split(part.lower())
        grams = {s[i : i + 2] for s in segments for i in range(len(s) - 1)}
        matches = sum(g in text for g in grams)
        strength.append(
            (
                _predicate(part, text) and _field_present(part, text),
                matches / max(1, len(grams)),
                matches,
            )
        )
    return strength.index(max(strength))


_LIMIT = re.compile(r"[，,；;]\s*(?:但|仍|还)?(?:尚)?未测(?:试|量)?")
_MEASURE = re.compile(
    r"^(?:中位数|均值|平均值|最大值|最小值)?(?:约为|为|是|约|[:：])?"
    r"\d+(?:\.\d+)?(?:" + UNITS + r")$",
    re.I,
)


def _limited_measurement(field, quote):
    """Keep the original caveat. The complete quote must still fail the full-answer check."""
    limit = _LIMIT.search(quote)
    if not limit:
        return False
    measured = ask_fields.claim(quote[: limit.start()])
    if not field.supports(measured) or NEGATIVE.search(measured):
        return False
    end = field.subject_end(measured)
    if end is None:
        return False
    tail = re.sub(r"\s+|的", "", measured[end:].lower())
    scope, found, value = tail.rpartition(field.name)
    # Only allow a direct statement or an intervening measurement condition.
    # Never assign the next subject's result to the one named in the question.
    if scope and not re.fullmatch(r"(?:在|于|经|实测|测得)[^，,；;和与、]*[，,]?", scope):
        return False
    return bool(found and _MEASURE.fullmatch(value) and _field_present(field.name, value))


def accepts(q, body, span):
    """Never promote a discussion, withdrawn statement or wrong dimension."""
    quote = body[span.start : span.end]
    if _REVOKED.search(quote) or re.match(
        r"\s*(?:该|此|上述|本|以上).{0,9}(?:作废|取消|撤回|撤销|失效)", body[span.end : span.end + 25]
    ):
        return False
    if _NON_RESULT.search(quote.strip()):
        return False
    dates = set(SCOPE.findall(q))
    when = set(SCOPE.findall(quote))
    if dates & _REVISION and not dates.intersection(when):
        return False
    if dates and when and not dates.intersection(when):
        return False
    parts = questions(q)
    if not parts:
        return False
    fields = ask_fields.extract(parts)
    if fields and not any(
        field.supports(quote) and _field_present(field.name, ask_fields.claim(quote))
        for field in fields
    ):
        return (
            len(parts) == len(fields) == 1
            and _predicate(parts[0], quote)
            and _limited_measurement(fields[0], quote)
        )
    if fields and len(fields) > 1:
        return True
    if not span.terms:
        part = parts[_closest(parts, quote)]
        # Existing retrieval has already bound shared-subject metrics independently.
        compound = bool(re.search(r"和|与|、|以及|分别", part))
        return _predicate(part, quote) and (compound or _field_present(part, quote))
    for part in parts:
        # An elliptical second question inherits the original subject, never
        # the subject of an unrelated document sharing the verb.
        if part != parts[0] and re.match("由谁|在哪|谁|几|多长|一[节次场]|何时", part):
            stem = re.split("的|从哪|在哪|由谁|几|一共|共有|多少", parts[0])[0].strip()
            if len(stem) >= 2 and stem not in quote:
                continue
        if not any(w in part.lower() for w in span.terms):
            if (
                len(parts) > 1
                and re.search("多久|多长时间|时长", part)
                and _field_present("时长", quote)
            ):
                return True
            continue
        if not _predicate(part, quote):
            continue
        if len(parts) > 1 and re.search("由谁|在哪里|在哪儿", part):
            action = re.split("由谁|在哪里|在哪儿", part)[-1].strip()
            if len(action) >= 2 and action not in quote:
                continue
        if fields:
            return True
        if not _STRICT.search(part) or (len(span.terms) >= 2 and re.search(r"花了|花费|费用", part)):
            return True
        if not _field_present(part, quote):
            continue
        subject = re.split(r"的|[？?]|何时|哪天|几时|有多|多少|实测|在哪|是什么|是哪里|是多少", part)[
            0
        ].strip()
        if len(subject) >= 2 and subject not in quote:
            continue
        if "实测" in part and "实测" not in quote:
            continue
        return True
    return False


def differs(q, items):
    departure = _DEPARTURE.match(q)
    if departure:
        # Conflicting values must concern the same service. Other nearby routes
        # can be offered for inspection, but cannot settle the question.
        items = [it for it in items if departure[1] in it.quote]
    seen = {}
    multi = len(questions(q)) > 1 or bool(re.search(r"和|与|各|分别|、|以及", q))
    date_answer = bool(re.search(r"何时|哪天|几月|什么时候|哪日|日期", q))
    parts = questions(q)
    for item in items:
        text = item.quote.lower()
        group = _closest(parts, text)
        if NEGATIVE.search(text):
            continue
        if not multi and _PERSON.search(q):
            person = re.search(r"(?:是|为|由)([^，。；、]{2,10}?)(?:担任)?[。；]?$", text)
            if person:
                key = ("person", group)
                if key in seen and seen[key] != person[1]:
                    return True
                seen[key] = person[1]
        if not multi and _LOCATION.search(q):
            place = _PLACE.search(text)
            if place:
                key = ("place", group)
                if key in seen and seen[key] != place[1]:
                    return True
                seen[key] = place[1]
        if date_answer:
            dates = _DATES.findall(text)
            if len(dates) == 1:
                date = dates[0].replace("号", "日")
                key = ("date", group, text[: text.find(dates[0])][-4:] if multi else "")
                if key in seen and seen[key] != date:
                    return True
                seen[key] = date
        scope = tuple(SCOPE.findall(text))
        for m in NUMBER.finditer(text):
            prefix = re.sub(r"[为是共约达有了\s：:]+$", "", text[: m.start()])
            field = prefix[-4:] if multi else ""
            key = (group, scope, field, m[2])
            value = _number(m[1])
            if key in seen and seen[key][0] != value and seen[key][1] != item.id:
                return True
            seen[key] = (value, item.id)
    return False


def context_only(q, body, span):
    """A notice of sale or an undetermined date can be shown only as a gap."""
    if len(questions(q)) != 1 or len(span.terms) != 1 or len(span.terms[0]) < 3:
        return False
    quote = body[span.start : span.end]
    if _REVOKED.search(quote) or _NON_RESULT.search(quote.strip()):
        return False
    if re.search("多少钱|价格|费用|票价|金额|经费|预算", q) and re.search(
        "开售|在售|已售|售罄|讨论中|待定|未确定|未公布", quote
    ):
        return not _field_present(q, quote)
    return bool(
        re.search("时间|日期|哪天|什么时候", q) and re.search("尚未确定|暂未确定|未公布|待定", quote)
    )


def incomplete(q, items):
    departure = _DEPARTURE.match(q)
    if departure and any(departure[1] not in it.quote for it in items):
        return True
    text = "\n".join(i.quote for i in items)
    if not set(SCOPE.findall(q)).issubset(set(SCOPE.findall(text))):
        return True
    parts = questions(q)
    requested = re.match(r"(.+?)(?:和|与|以及)(.+?)(?:分别|各自|各)", q)
    if requested and len(items) < 2 and not all(term in text for term in requested.groups()):
        return True
    fields = ask_fields.extract(parts)
    if fields and any(not any(field.supports(i.quote) for i in items) for field in fields):
        return True
    if not fields and len(parts) > 1 and len({_closest(parts, it.quote) for it in items}) < len(parts):
        return True
    if any(NEGATIVE.search(i.quote) for i in items):
        return True
    if not _field_present(q, text):
        return True
    for unit in re.findall(rf"(?:多少|几)({UNITS})", q):
        if not re.search(NUM + r"\s*" + unit, text):
            return True
    if re.search(r"为什么|为何|原因|引起|导致", q) and not re.search(
        "因为|由于|原因是|造成|导致", text
    ):
        return True
    return False
