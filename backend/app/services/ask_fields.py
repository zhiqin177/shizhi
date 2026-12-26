"""Bind explicit subject/field pairs before ranking, including inherited subjects.

Only parse unambiguous grammatical forms. A query with no explicit field
continues to use retrieval's evidence and passage checks.
"""

import re
from dataclasses import dataclass

CALENDAR = re.compile(
    r"(?:[\d零〇一二三四五六七八九十]{2,4}年)?[\d一二三四五六七八九十]{1,3}月[\d一二三四五六七八九十]{1,3}[日号]"
)
_MULTI = re.compile(r"以及|[和与、]")
_END = re.compile(
    r"(?:分别|各自|各)?(?:是|为)?(?:多少|在哪里|在哪儿|在哪|何时|谁|几号|哪一天|什么时候|哪天|什么|呢)$"
)
_PHYSICAL = {
    "长度": r"毫米|厘米|米|公里|英尺|km|mm|cm|m\b",
    "宽度": r"毫米|厘米|米|公里|km|mm|cm|m\b",
    "高度": r"毫米|厘米|米|公里|km|mm|cm|m\b",
    "重量": r"克|公斤|千克|吨|斤|kg|g\b",
    "速度": r"[kmg]?b(?:it)?(?:/s|ps)|公里|千米|米[/每]|km/h|m/s|兆",
    "面积": r"亩|平方|公顷|㎡|m²",
}
_VALUE = r"[0-9一二三四五六七八九十百千万两零〇]\s*"
_UNAVAILABLE = re.compile(r"尚未|未公布|暂无|未测|待定|未知|再通知|仅为目标|尚无|未披露|待确认")

_WRAPPERS = dict(zip("（(【[「『《“", "）)】]」』》”", strict=True))


_HEADLINE = re.compile(r"^\s*(?:[-*•]\s*)?【[^】\n]+】[^｜|\n]+[｜|]")


def claim(quote):
    """The title of a structured bulletin is a search lead, not a measured fact."""
    return _HEADLINE.sub("", quote, count=1)


def _normalize(text):
    return re.sub(r"的|[\s，,]", "", text.lower())


@dataclass(frozen=True, slots=True)
class Field:
    subject: str
    name: str
    date: str

    def subject_end(self, quote):
        """Return a source offset, preserving real word boundaries around model names."""
        text = _normalize(quote)
        if self.subject not in text:
            return None
        positions = [m.start() for m in re.finditer(r"[^的\s，,]", quote) for _ in m.group().lower()]
        for match in reversed(list(re.finditer(re.escape(self.subject), text))):
            start, end = positions[match.start()], positions[match.end() - 1] + 1
            if self.subject[0].isascii() and re.search(r"[A-Za-z0-9_][.+-]?$", quote[:start]):
                continue
            if self.subject[-1].isascii() and re.match(r"[.+-]?[A-Za-z0-9_]", quote[end:]):
                continue
            # Ignore paired punctuation enclosing the name, never a following word.
            left, right = quote[:start].rstrip(), quote[end:].lstrip()
            if left and right and _WRAPPERS.get(left[-1]) == right[0]:
                return len(quote) - len(right) + 1
            return end
        return None

    def supports(self, quote):
        quote = claim(quote)
        if self.date and self.date not in quote:
            return False
        text = _normalize(quote)
        if self.name not in text or self.subject_end(quote) is None:
            return False
        if (
            self.name in ("负责人", "队长", "班长", "社长", "会长", "主席", "领队")
            and "副" + self.name in text
        ):
            return False
        if _UNAVAILABLE.search(text):
            return False
        for dimension, unit in _PHYSICAL.items():
            if self.name.endswith(dimension) and not re.search(_VALUE + "(?:" + unit + ")", text, re.I):
                return False
        if self.name.endswith(("日期", "截止日", "到期日")) and not CALENDAR.search(text):
            return False
        return True


def extract(parts):
    fields = []
    inherited = ""
    for part in parts:
        dates = CALENDAR.findall(part)
        if len(dates) > 1:
            return ()
        text = CALENDAR.sub("", part).strip("，, ")
        if text.startswith("谁是"):
            text = text[2:]
        elif _END.search(text):
            text = _END.sub("", text)
        else:
            return ()
        subject, sep, tail = text.partition("的")
        if not sep and inherited and text.endswith(("时间", "日期", "地点", "费用", "人数")):
            subject, sep, tail = inherited, "的", text
        if not sep:
            subject, sep, tail = text.partition("实测")
            if not sep:
                return ()
            tail = sep + tail
        subject = _normalize(subject)
        if subject in ("它", "该产品", "其"):
            subject = inherited
        subject = re.sub(r"^一[台个款辆部]", "", subject)
        if len(subject) < 2:
            return ()
        inherited = subject
        for name in _MULTI.split(tail):
            name = _normalize(name)
            if len(name) < 2:
                return ()
            fields.append(Field(subject, name, dates[0] if dates else ""))
    return tuple(fields)
