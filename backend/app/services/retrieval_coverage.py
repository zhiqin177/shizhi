"""Test what the chosen passages establish before paging.

A locator is still visible when it does not establish an answer. A report
saying a study is planned doesn't supply the study or its interview script.
"""

import re

from app.services.retrieval_match import literal_match
from app.services.retrieval_types import Passage, Plan

_FORMAT = re.compile(
    r"提纲|大纲|纲要|(?:^|[#\s|｜])目录(?:[：:\s]|$)|问题列表|问卷|问题清单|提问清单|"
    r"报告框架|写作框架|章节结构|模板|模版|样板|范本|访谈题|访谈指南|"
    r"\b(?:template|outline|questionnaire)\b",
    re.I,
)
# A mention in a schedule or a report isn't the requested document. Look for
# a section list, prompt or field after the label, not just the label itself.
_OUTLINE_CONTENT = re.compile(
    r"(?:^|[\n：:；;，,\s])(?:[-*]\s+|[（(]?[一二三四五六七八九十\d]+[、.）)]|第[一二三四五六七八九十\d]+[章节])\s*\w|"
    r"(?:列出|列了|包含|包括|分为|分成|涵盖|依次为|分别为|围绕)[^。；\n]{1,32}[、，和及与]\w|"
    r"\w、\w|先(?:问|写|列|介绍|记录)[^。；]{1,40}(?:再|随后|然后)|"
    r"(?:问题|提问|题目|问|章节|议题|访谈题)[一二三四五六七八九十\d]*[：:\s]\s*\w|"
    r"\w[？?]|_{2,}|\{\{[^{}]+\}\}"
)
_OUTLINE_NOTICE = re.compile(
    r"^(?:的?写法|是否|怎么|如何|何时|还没|尚未|暂未|尚无|待[写补编]|未完成|没有成稿|未成稿)|"
    r"(?:拟|计划|打算|准备|讨论|考虑|下周|明天)[^。\n]{0,12}(?:起草|编写|制定|撰写|发布|提交)"
)
_NOT_OUTLINE = re.compile(r"讨论|拟测|实测|原报告|测试报告|计划|打算|准备|预定|预计")


def _outline(title: str, body: str, span: Passage) -> bool:
    quote = body[span.start : span.end]
    content = quote.removeprefix("# " + title).strip()
    if label := _FORMAT.search(content):
        tail = content[label.end() :].strip()
        if tail:
            return bool(_OUTLINE_CONTENT.search(tail) and not _OUTLINE_NOTICE.search(tail))
        # A ranked section heading can end immediately before its first
        # prompt. Verify that line locally without changing the quoted slice.
        if _NOT_OUTLINE.search(content[: label.start()]):
            return False
        next_line = re.match(r"[ \t]*\r?\n[ \t]*([^\r\n]+)", body[span.end : span.end + 320])
        if not next_line or next_line[1].lstrip().startswith("#"):
            return False
        content = next_line[1]
    elif not _FORMAT.search(title):
        return False
    return bool(_OUTLINE_CONTENT.search(content) and not _NOT_OUTLINE.search(content))


_ORG = r"(?:实验室|实验中心|检测中心|机构|公司|商家|研究所|研究院)"
# A forwarding feature, a ban on reproduction and an actual republication
# credit have different meanings. Don't reject a measurement on "转发" alone.
_REPUBLISHED = re.compile(
    r"转载自|转自|原载于|摘自|转发自|摘编自|转述|引述|转引自|(?:据|根据)[^。，\n]{1,24}(?:原文|报告)改写|"
    r"(?:^|[\s【\[（(—｜|_-]|本文|本稿|媒体|原文|仅为)(?:转载|摘编|转发)(?=[】\]）)｜|：:。]|\s|$)"
    r"(?!\s*(?:功能|按钮|速率|速度|性能|模式|测试|消息))|"
    r"(?:转载|转发|摘编)\s*\d{1,5}$|(?:转载|转发)(?:稿|件|分享|的是|了?(?:原文|报告|文章|实验室))|"
    rf"(?:{_ORG}\s*(?:[甲乙丙丁]|[A-Z0-9]+)?|[甲乙丙丁]方)\s*(?:转载|转发|摘编)"
    r"(?!\s*(?:功能|按钮|速率|速度|性能|模式|测试|消息|服务))"
    rf"(?=\s*[：:｜|《【\[]|[^，。；\n]{{0,24}}(?:报告|实测|数据|测量|原文|检测结果|{_ORG}))|"
    r"二次转发(?=[。.]|$)|(?<!禁止)(?<!不得)(?<!严禁)(?<!切勿)转载[。.]?$|(?:评估|评测|报告|记录)转发$",
    re.M,
)
_PRIMARY = re.compile(r"实测|复测|测量|测得|原始记录|原报告|原始报告|测试原文")
_COPY_REQUEST = re.compile(r"转载|转发(?!功能|按钮|速|性)|转述|报[道导]|摘编|引用")
_DISCUSSION = re.compile(
    r"(?:只|仅)(?:是|为|有|作|做|供|提供)?(?:一次)?讨论|纯讨论|未曾实测|"
    r"讨论[^。；\n]{0,18}(?:暂无|没有|尚无|未产出)(?:实际|实测|测量|有效)?(?:结论|结果|读数|数据)"
)
_LATER_RESULT = re.compile(r"(?:后续|现已|最终|随后|实际)(?:实测|测得|测出|复测|测试结果)")
_COUNT = "零一二三四五六七八九十"
_PLURAL = re.compile(
    rf"(?<!\d)([两多几数二三四五六七八九十2-9]|10)[家个所]\s*(?:(?:不同|独立)的?)?{_ORG}"
)
_MEASURE = re.compile(
    r"实测|复测|检测|测量|测试|测得|测出|读数|测评|评测|结果|(?:各|分别)(?:是|为|有)?多少"
)
_BOTH = re.compile(rf"(?:{_ORG})?甲(?:方|{_ORG})?\s*[、和与及跟]?\s*(?:{_ORG})?乙(?:方|{_ORG})?")
_PARTIES = re.compile(r"双方|(?:两|多|几|2)[家方]|两份独立")
_LABEL = r"(?:[甲乙丙丁戊己庚辛壬癸]|[A-Z][A-Z0-9]*(?![a-zA-Z0-9]))"
_MARKED = re.compile(
    rf"{_ORG}\s*({_LABEL}|\d+(?=\s*(?:[：:｜|]|测得|实测|复测|独立|报告|记录|$)))|"
    rf"({_LABEL})(?:方)?\s*{_ORG}|([甲乙丙丁])(?:方|(?=测得|测出|实测|复测))"
)
_NAMED = re.compile(
    rf"(?:^|[，,；;：:。#\s｜|【（(]|来自|由)(?:(?:本次|此次)?(?:来自|由|据))?"
    rf"([\u3400-\u9fffA-Za-z0-9]{{1,12}}?){_ORG}"
    r"(?=实测|测得|测出|复测|独立|测试|测量|检测|的|记录|报告|[：:\s，,。｜|】）)]|$)"
)
_GENERIC = re.compile(
    rf"{_ORG}|某|匿名|未具名|另一|[一两二三四五六七八九十几多数\d]家|独立|双方|本地|第三方|我们|"
    r"^(?:[本另对我该各此新]|我方|对方|本次|此次|其他)$"
)


def _required(query: str) -> int:
    if match := _PLURAL.search(query):
        count = match[1]
        if count.isdigit():
            return int(count)
        return _COUNT.index(count) if count in _COUNT else 2
    if pair := _BOTH.search(query):
        if _MEASURE.search(query) or re.search(_ORG, pair[0]):
            return 2
    if _MEASURE.search(query) and _PARTIES.search(query):
        return 2
    return 1


def _speaker(title: str, quote: str) -> tuple[str, ...]:
    # The sides being compared are not bylines. A joint observation or an
    # ambiguous attribution cannot establish independent measurements.
    for line in (quote.removeprefix("# " + title).strip(), title):
        if re.search(r"(?:联合|共同)(?:测|实测)", line):
            return ()
        line = _BOTH.sub("", line)
        labels = {label for match in _MARKED.findall(line) for label in match if label}
        names = {
            name.casefold()
            for name in _NAMED.findall(line)
            if not name.isdigit()
            and not _GENERIC.search(name)
            and not re.fullmatch(rf"(?:{_LABEL})(?:方)?", name)
        }
        if labels or names:
            witnesses = labels | names
            return tuple(witnesses) if len(witnesses) == 1 else ()
    return ()


# A measurement can inherit an omitted subject from its heading. A named
# field in the reading itself takes precedence over that heading.
_READING_LABEL = re.compile(
    r"(?:(?:实测|测量|检测|测试)的|(?:实测|测量|检测|测试|受测|被测)?(?:对象|指标|项目|产品))"
    r"\s*(?:为|是|[：:])\s*([^，,；;。\n]+)"
)
_READING_NUMBER = re.compile(
    r"(?<![a-zA-Z0-9.])[+\-−]?\d+(?:\.\d+)?|"
    r"(?<=[为是达得：:])[零一二三四五六七八九十百千万点]+"
)
# Only reject a *known*, incompatible dimension for an abbreviated reading.
# Neither the unit nor the number can supply the name of the tested product.
_DIMENSIONS = (
    (re.compile(r"噪声|噪音|声级"), re.compile(r"分贝|dB")),
    (re.compile(r"功率|功耗"), re.compile(r"[µmkMG]?W|[毫千]?瓦")),
    (re.compile(r"温度|气温"), re.compile(r"℃|℉|°[CF]|摄氏度|华氏度")),
    (re.compile(r"电压"), re.compile(r"[µmk]?V|[毫千]?伏")),
    (re.compile(r"频率"), re.compile(r"[kMG]?Hz|[千兆]?赫兹")),
)


def _wrong_unit(query: str, suffix: str) -> bool:
    suffix = suffix.lstrip()
    for label, unit in _DIMENSIONS:
        if (found := unit.match(suffix)) and not re.match("[A-Za-z]", suffix[found.end() :]):
            return not label.search(query) and any(name.search(query) for name, _ in _DIMENSIONS)
    return False


_READING_COMPARISON = re.compile(r"比[^。；，、]{1,32}(?:高|低|多|少|快|慢)(?:了|出)?\s*$")
_READING_WORDS = re.compile(
    r"(?:实测|测得|测出|测量|复测|检测|测试|观测)值?|读数|记录|报告|结果|数值|本次|此次|独立|"
    r"(?:对象|指标|项目|产品|值)(?=\s*[为是：:])|"
    r"(?:室温|常温|标准)?(?:环境|条件)下|平均值?|峰值|最大值?|最小值?|中位数|约为?|达到?|为|是|的|对|经|由|[：:\s【】《》]+"
)


def _compatible_reading(plan: Plan, title: str, quote: str, following: str) -> bool:
    text = quote.removeprefix("# " + title).strip()
    if not _READING_NUMBER.search(text):
        return True
    topics = [
        group
        for group in (*plan.groups, *((word,) for word in plan.must))
        if not (
            _MEASURE.fullmatch(group[0])
            or re.fullmatch(_ORG, group[0])
            or _MARKED.fullmatch(group[0])
            or group == ("甲", "乙")
        )
    ]
    if not topics:
        return True

    def known(field: str) -> bool:
        return any(
            field == term or (len(field) >= 2 and field in term) for group in topics for term in group
        )

    def consistent(phrase: str) -> bool:
        # Ignore attribution, measurement syntax and the value itself. A
        # remaining noun must belong to the requested topic, not just the title.
        phrase = _BOTH.sub("", _PLURAL.sub("", phrase))
        phrase = _PARTIES.sub("", phrase)
        phrase = _MARKED.sub("", phrase)
        phrase = _NAMED.sub("", phrase)
        for field in _READING_WORDS.split(phrase):
            if not field or known(field):
                continue
            for group in topics:
                for term in group:
                    if term in field:
                        field = field.replace(term, "")
                        break
            if field:
                return False
        return True

    # A short, immediately adjacent label can disqualify a reading, but
    # cannot add a missing claim to the ranked passage.
    if any(not consistent(name.strip()) for name in _READING_LABEL.findall(text)):
        return False
    if label := _READING_LABEL.match(following.lstrip(" 。；\t")):
        if not consistent(label[1].strip()):
            return False

    for sentence in re.split(r"[。；;！\n]", text):
        lead = ""
        for clause in re.split(r"[，、]|,(?!\d)", sentence):
            numbers = list(_READING_NUMBER.finditer(clause))
            if not numbers:
                lead = clause
                continue
            last = numbers[-1]
            prefix = clause[: last.start()]
            if not _READING_COMPARISON.search(prefix):
                if all(any(literal_match(term, clause) for term in group) for group in topics):
                    return True
                if (
                    consistent(prefix)
                    and (not lead or consistent(lead))
                    and not _wrong_unit(plan.query, clause[last.end() :])
                ):
                    return True
            # A later peak or average still refers to this observation.
            lead = prefix
    return False


def target(plan: Plan, title: str, body: str, span: Passage) -> tuple[bool, tuple[str, ...]]:
    if span.related or span.end <= span.start:
        return False, ()
    if plan.intent == "outline":
        return span.kind == "plan" and _outline(title, body, span), ()
    if plan.intent == "history":
        return True, ()
    if span.kind != "result":
        return False, ()
    quote = body[span.start : span.end]
    discussion = _DISCUSSION.search(quote)
    if discussion and not _LATER_RESULT.search(quote, discussion.end()):
        return False, ()
    multi = _required(plan.query) > 1
    if multi or _PRIMARY.search(plan.query):
        if (multi or not _COPY_REQUEST.search(plan.query)) and any(
            _REPUBLISHED.search(text) for text in (title, quote, body[:300], body[-300:])
        ):
            return False, ()
        if multi:
            if not _compatible_reading(plan, title, quote, body[span.end : span.end + 96]):
                return False, ()
            speakers = _speaker(title, quote)
            if _BOTH.search(plan.query) and speakers and speakers[0] not in ("甲", "乙"):
                return False, ()
            return bool(speakers), speakers
    return True, ()


def prioritize(plan, items):
    """Decide completeness on the requested scope, not the current page."""
    witnesses = set()
    required = _required(plan.query)
    found = 0
    for pos, item in enumerate(items):
        if not item.sufficient:
            continue
        if required > 1:
            if len(item.witnesses) != 1 or item.witnesses[0] in witnesses:
                continue
            witnesses.update(item.witnesses)
        if pos > found:
            items.insert(found, items.pop(pos))
        found += 1
        if found >= required:
            return True
    return False
