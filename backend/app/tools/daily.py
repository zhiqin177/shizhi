"""Read local, explicitly scoped daily deliveries. Never dereference material or start a client."""

import json
import re
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from urllib.parse import unquote, urlsplit

from app.services import quality
from app.services.research import INJECTION, SHANGHAI, digest, usable_answer
from app.tools import daily_progress
from app.tools.conversations import parse_export, signature
from app.tools.documents import (
    MAX_TEXT,
    ReadIssue,
    clean_text,
    direct_files,
    private_text,
    read_bytes,
    safe_filename,
    text_bytes,
)

# The shared Origin.kind is an internal format tag. Only the actual
# owner-scoped grant can identify the delivery channel.
CHANNEL_NAMES = {"grok_daily": "Grok Bot 日报", "grok_file": "指定文件", "grok_folder": "专用文件夹"}
KINDS = tuple(CHANNEL_NAMES)
DEFAULT_TITLE = "每日资讯"
LEGACY_TITLE = "Grok Bot 每日资讯"
TIMES = (540, 550, 570, 600)
EXTENSIONS = {".md", ".txt", ".json", ".jsonl"}
MARKER = re.compile(
    r"日报|早报|简报|早间.{0,8}(?:新闻|资讯|动态)|(?:今天|今日|每日|早上|每天|最新|每日一份).{0,24}(?:热点|新闻|资讯|动态|快讯|信息汇总|产品更新)|(?:AI|产品|科技|模型|行业).{0,4}(?:资讯|新闻|动态|快讯|速报)|daily (?:news|brief|digest)|morning briefing",
    re.I,
)
SETUP = re.compile(
    r"(?:如何|怎样|怎么|什么是|设置|配置|修改|创建|取消|关闭|模板|示例|定时任务|操作步骤|可以帮你|已为你|提醒我|[？?]|how to|set up|configure)",
    re.I,
)
INTRO = re.compile(
    r"^(?:以下|下面|这里|这是|为你|给你|我为你|这是为你).{0,25}(?:更新|动态|资讯|汇总|整理|快讯|日报|早报|新闻|要闻|简报|摘要|消息|盘点)[：:。！!\s]*$",
    re.I,
)
SETUP_STEP = re.compile(
    r"^(?:先|首先|然后|接着|最后|再|请|打开后)?(?:点[击按]|勾选|前往|选择(?:时间|频率|推送|每天|日期)|打开(?:设置|应用|客户端|定时|提醒|任务)|设置(?:发送|时间|频率|每天|定时)|保存(?:设置|配置)|确认(?:保存|开启)|进入(?:设置|任务)|启用(?:开关|定时)|创建(?:任务|定时)|更改(?:时间|频率)|粘贴(?:以下|提示词)|select (?:a )?time|click |open settings)",
    re.I,
)
DATE = re.compile(r"(?<!\d)(20\d\d)[年./-](\d{1,2})[月./-](\d{1,2})日?(?!\d)")
CLOCK = re.compile(
    r"20[0-9]{2}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}(?::[0-9]{2})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])?"
)
LINK = re.compile(r"https?://[^\s<>｜|，。；）】\]\)]+", re.I)
START = re.compile(r"^(?:[-+*•]\s+|\d{1,6}\s*[.、)）]\s*|#{2,4}\s+)")
ROLE = re.compile(
    r"^[【\[]?(热传待核|热议待核|存疑|更正|官方发布|官方公告|发布|公告|独立评测|第三方评测|第三方实测|评测|实测|社区网评|社区反馈|用户反馈|个人反馈|网评|反馈|产品方法|产品实践|PM 方法|方法|资讯)[】\]：:｜| ]+",
    re.I,
)
REVIEW = ("热传待核", "热议待核", "存疑", "更正")
CHANNEL = {
    "official": "官方发布 官方公告 发布 公告",
    "independent": "独立评测 第三方评测 第三方实测 评测 实测",
    "community": "社区网评 社区反馈 用户反馈 个人反馈 网评 反馈",
    "practice": "产品方法 产品实践 PM方法 方法",
}
FIELDS = {
    "范围": "scope",
    "适用范围": "scope",
    "任务": "task",
    "场景": "task",
    "条件": "conditions",
    "对照": "comparison",
    "比较对象": "comparison",
    "结果": "result",
    "局限": "limitation",
}
FIELD_NAMES = {
    "scope": "范围",
    "task": "任务",
    "conditions": "条件",
    "comparison": "对照",
    "result": "结果",
    "limitation": "局限",
}


@dataclass(frozen=True)
class Report:
    ref: str
    title: str
    text: str
    at: int
    group: str = ""
    part: int = 0
    total: int = 0
    legacy_ref: str = ""
    generated_heading: bool = False


@dataclass(frozen=True)
class Item:
    title: str
    excerpt: str
    channel: str
    url: str
    facts: dict[str, str]
    published_at: int
    stated_date: bool
    prior_anchor: "Item | None" = field(default=None, repr=False, compare=False)
    stated_time: bool = False
    prior_time: "Item | None" = field(default=None, repr=False, compare=False)
    prior_fragments: tuple["Item", ...] = field(default=(), repr=False, compare=False)

    def prior_versions(self):
        """Earlier projections are deletion candidates only, never evidence."""
        for item in (self, *self.prior_fragments):
            if item is not self:
                yield item
            if item.prior_time:
                yield item.prior_time
            if item.prior_anchor:
                yield item.prior_anchor
                if item.prior_anchor.prior_time:
                    yield item.prior_anchor.prior_time


def local(ms):
    return datetime.fromtimestamp(ms / 1000, SHANGHAI)


def day(ms):
    return local(ms).date().isoformat()


def schedule(now):
    today = local(now).replace(hour=0, minute=0, second=0, microsecond=0)
    return [int((today + timedelta(minutes=t)).timestamp()) * 1000 for t in TIMES]


def due(source, now):
    if not source.enabled or not source.automatic:
        return False
    attempts = schedule(now)
    last = source.last_attempt or 0
    if now < attempts[0]:
        # Reopening before 09:00 must not pick up a pre-delivered morning file.
        # Pending days are included with the next authorized daytime intake.
        return False
    if last < attempts[0]:
        return True
    if source.checkpoint.get("daily_received") == day(now) and not daily_progress.pending(
        source.checkpoint, day(now)
    ):
        return False
    return any(last < point <= now for point in attempts[1:])


def expected_day(now):
    return day(now - 86_400_000) if now < schedule(now)[0] else day(now)


def active_window(grant, now):
    # No initial history sweep. On a later restart permit only dates since the last completed intake.
    start = max(
        grant.checkpoint.get("daily_received", ""),
        grant.checkpoint.get("daily_since", day(grant.created_at)),
    )
    return start, day(now)


def report_time(title, stamp):
    match = DATE.search(title)
    if not match:
        return stamp
    try:
        date = datetime(*map(int, match.groups()), tzinfo=SHANGHAI)
        return stamp if local(stamp).date() == date.date() else int(date.timestamp()) * 1000
    except (OSError, OverflowError, ValueError):
        raise ReadIssue("daily_format") from None


def instructions(text):
    """Reject setup and confirmation text before it can suppress later inbox checks."""
    lines = text.splitlines()
    if not lines:
        return False
    heading = lines[0].strip(" #*")
    if (
        MARKER.search(heading[:150])
        and SETUP.search(heading)
        and not ROLE.match(START.sub("", heading))
    ):
        return True
    for raw in lines[:6]:
        line = START.sub("", raw.strip().replace("**", "")).strip()
        if ROLE.match(line):
            return False
        if SETUP_STEP.match(line) or re.search(
            r"已(?:经)?(?:为你|帮你)?(?:安排|开启|设好|设定|设置|创建)|将(?:在)?每天.{0,18}(?:发送|推送)|(?:可按|按照|按)以下步骤",
            line,
        ):
            return True
    return False


def without_operations(text):
    """Keep the original format unless a separate administrative line is present."""
    if not text or private_text(text) or INJECTION.search(text):
        return text
    lines = text.splitlines()
    kept = []
    for raw in lines:
        candidate = START.sub("", raw.strip().replace("**", "")).strip()
        if quality.noise(candidate):
            continue
        kept.append(raw)
    return text if len(kept) == len(lines) else "\n".join(kept)


# A correction to one numbered part must not revise its siblings. A normal daily
# digest without an explicit subdivision retains its historical identity.
PART = re.compile(
    r"第\s*(\d+)\s*(批|轮|部分)"
    r"(?:\s*(?:[/／·，,、(（]\s*)?共\s*(\d+)\s*(?:批|轮|部分)[）)]?)?\s*$"
)
LANE = re.compile(r"(?:[·|｜]\s*)(快讯|深读)\s*$")


def identified(msg, title, text, at):
    old = digest(msg.thread, msg.request or msg.ref, day(at))
    match = PART.search(title)
    lane = LANE.search(title)
    if not match and not lane:
        return Report(old, title, text, at)
    part = int(match[1]) if match else 0
    total = int(match[3] or 0) if match else 0
    if (
        (match and (part == 0 or (match[3] and total == 0)))
        or max(part, total) > 10000
        or (total and part > total)
    ):
        raise ReadIssue("daily_format")
    # The date is already bound separately. Only the heading, never the body,
    # supplies the topic and the fast/deep channel.
    prefix = title[: match.start()] if match else title
    scope = re.sub(r"[\s·|｜]+", "", DATE.sub("", prefix))
    group = digest(
        "daily-group-v1", msg.thread, msg.request or "", day(at), scope, match[2] if match else "lane"
    )
    ref = digest("daily-part-v1", group, part or msg.ref or msg.request)
    return Report(ref, title, text, at, group if match else "", part, total, old)


def deliveries(messages, issue=None, *, as_of=None):
    """Scheduled replies can be unpaired. Accept only a complete, labeled daily result."""
    if as_of is not None:
        # A backdated heading cannot admit a delivery after confirmation.
        messages = [msg for msg in messages if msg.at <= as_of]

    def reject(code):
        if issue is not None:
            issue(code)
            # The source checkpoint retains this gap until the export is corrected.
            issue("incomplete")

    requests = {
        (m.thread, m.request)
        for m in messages
        if m.role == "user"
        and m.complete
        and m.request
        and MARKER.search(m.text[:300])
        and not INJECTION.search(m.text)
        and not instructions(m.text)
    }
    result = []
    for msg in messages:
        if msg.role not in ("assistant", "delivery") or not msg.complete:
            continue
        if len(msg.text) > MAX_TEXT:
            heading = msg.text[:150].split("\n", 1)[0]
            if MARKER.search(heading[:100]) or (msg.thread, msg.request) in requests:
                reject("too_large")
            continue
        text, why = usable_answer(
            replace(msg, text=without_operations(msg.text)), filter_approvals=False
        )
        if why:
            continue
        lines = text.splitlines()
        heading = lines[0].strip(" #*")
        marker = bool(MARKER.search(heading[:100]))
        if msg.role == "delivery":
            # Direct events may not inherit a label from a nearby prompt or request.
            if not marker or not (
                DATE.search(heading[:150])
                or re.search(
                    r"日报|早报|简报|早间|今日|今天|每日|每天|daily|morning|today", heading[:100], re.I
                )
            ):
                continue
            if re.search(r"已(?:经)?(?:安排|设定|设置|开启|创建)|将(?:在)?每天", heading):
                continue
        if not marker and (msg.thread, msg.request) not in requests:
            continue
        # A conversation about scheduling is not a delivery. Require news evidence as well
        # as a recognizable heading or an exact, paired request for this digest.
        if instructions(text) or not any(
            START.match(line.strip()) or ROLE.match(line.strip(" *")) or LINK.search(line)
            for line in lines
        ):
            continue
        title = heading[:150] if marker else DEFAULT_TITLE
        try:
            at = report_time(title, msg.at)
        except ReadIssue:
            continue
        if not at or not parts(text, at, msg.at or at):
            continue
        try:
            result.append(identified(msg, title, text, at))
        except ReadIssue as exc:
            reject(exc.code)
    return result


def string(value):
    if value is None:
        return ""
    if not isinstance(value, str) or private_text(value) or len(value) > 2000:
        raise ReadIssue("daily_format")
    return " ".join(value.split())


def clock_stamp(value: str) -> int:
    """Only a complete, isolated timestamp can supply a publication minute."""
    try:
        moment = datetime.fromisoformat(value)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=SHANGHAI)
        return int(moment.timestamp() * 1000)
    except (ValueError, OverflowError, OSError):
        raise ReadIssue("daily_format") from None


def structured(data, stamp, ref):
    raw = data.get("date")
    if raw is not None:
        if not isinstance(raw, str) or not DATE.fullmatch(raw):
            raise ReadIssue("daily_format")
        stamp = report_time(raw, stamp)
    heading = string(data.get("title"))
    title = heading or DEFAULT_TITLE
    items = data.get("items")
    if not isinstance(items, list) or not items:
        raise ReadIssue("daily_format")
    lines = ["# " + title]
    for row in items:
        if not isinstance(row, dict):
            raise ReadIssue("daily_format")
        label = string(row.get("type")) or "资讯"
        label = {
            "announcement": "官方发布",
            "benchmark": "独立评测",
            "feedback": "个人反馈",
            "practice": "产品方法",
        }.get(label, label)
        text = string(row.get("summary") or row.get("excerpt") or row.get("text"))
        headline = string(row.get("title"))
        if not text and not headline:
            raise ReadIssue("daily_format")
        date = string(row.get("published_at"))
        if CLOCK.fullmatch(date):
            clock_stamp(date)
        elif date and not DATE.fullmatch(date):
            raise ReadIssue("daily_format")
        fields = [
            "【" + label + "】",
            " ".join(filter(None, (string(row.get("model")), string(row.get("version")), headline))),
            text,
        ]
        fields.extend(
            name + "：" + string(row[key]) for key, name in FIELD_NAMES.items() if row.get(key)
        )
        fields.extend([date, string(row.get("url"))])
        lines.append("- " + "｜".join(x for x in fields if x))
    return Report(ref, title[:150], clean_text("\n".join(lines)), stamp, generated_heading=not heading)


def parse_file(raw, path, ref, stamp, issue, *, selected=False):
    suffix = path.suffix.lower()
    if suffix in {".json", ".jsonl"}:
        if suffix == ".json":
            try:
                data = json.loads(text_bytes(raw))
            except (ValueError, RecursionError):
                raise ReadIssue("invalid_text") from None
            if isinstance(data, dict) and "items" in data:
                if not selected and not MARKER.search(path.stem + " " + string(data.get("title"))):
                    raise ReadIssue("daily_format")
                return [structured(data, stamp, ref)]
        return deliveries(parse_export(raw, path, "grok", ref, 0, issue), issue)
    text = clean_text(text_bytes(raw))
    first = text.splitlines()[0].strip(" #*")
    if not selected and not MARKER.search(path.stem + " " + first):
        raise ReadIssue("daily_format")
    if INJECTION.search(text):
        raise ReadIssue("sensitive")
    title = first if MARKER.search(first) or text.startswith("# ") else DEFAULT_TITLE
    at = report_time(title + " " + path.stem, stamp)
    return [Report(ref, title[:150], text, at)]


def files(source, path, issue, active, *, retries=None):
    single = source.kind == "grok_file"
    paths = [path] if single else direct_files(path)
    if retries:
        paths = retries.paths(paths, active)
    count = 0
    for item in paths:
        active(force=True)
        if item.suffix.lower() not in EXTENSIONS:
            continue
        attempted = False
        try:
            name = safe_filename(item.name, EXTENSIONS)
            ref = digest("daily", name)
            sig, stamp = signature(item)
            if source.checkpoint.get(ref) == sig:
                continue
            count += 1
            if count > 100:
                raise ReadIssue("scan_limit")
            attempted = True
            raw = read_bytes(item, 1024 * 1024)
            if signature(item)[0] != sig:
                raise ReadIssue("changed")
            try:
                reports = parse_file(raw, item, ref, stamp, issue, selected=single)
            except ReadIssue as exc:
                # Only this input exceeded the parser's row budget. Whole-scan
                # deadlines and directory/file limits still stop the entire job.
                if exc.code != "scan_limit" or not retries:
                    raise
                raise ReadIssue("too_large") from None
            yield ref, sig, reports
        except ReadIssue as exc:
            if exc.code in ("paused", "interrupted", "scan_limit"):
                raise
            issue(exc.code)
        except OSError:
            issue("unreadable")
        else:
            continue
        if attempted and retries:
            retries.on_error()


def public_link(raw):
    """An optional visible reference, never a destination requested by the application."""
    try:
        if (
            len(raw) > 400
            or not raw.isascii()
            or re.search(r"[\x00-\x20\\@#<>\"']", raw)
            or private_text(raw)
        ):
            return ""
        parts = urlsplit(raw)
        host = parts.hostname or ""
        if (
            parts.scheme != "https"
            or parts.netloc.lower() != host
            or not re.fullmatch(r"(?:[a-z0-9-]+\.)+[a-z]{2,63}", host)
        ):
            return ""
        if host.endswith((".local", ".internal", ".home", ".lan", ".localhost", ".arpa", ".onion")):
            return ""
        if parts.query and not re.fullmatch(r"(?:id|v)=[\w-]{1,32}", parts.query):
            return ""
        path = unquote(parts.path, errors="strict")
        if (
            path.startswith("//")
            or re.search(r"[\x00-\x20\\?#@%]", path)
            or private_text(path)
            or ".." in path.split("/")
        ):
            return ""
        return raw
    except (ValueError, UnicodeError):
        return ""


NUMBERED_TOPIC = re.compile(r"^\d{1,6}[.)、）]\s+\*\*(.+?)\*\*(.*)$")
SUBPOINT = re.compile(r"^[ \t]+[-+*•]\s+(.+)$")


def grouped_topics(lines, *, fields=False):
    """Keep a numbered headline, nested details and source links in one evidence unit."""
    # Source admission happens in deliveries() and parse_file(). A selected
    # file or an exact reply to a daily request need not repeat a magic heading.
    if not any("**" in line for line in lines):
        return []
    topics = []
    current = None
    for i, raw in enumerate(lines):
        line = raw.strip()
        if not line:
            continue
        if match := NUMBERED_TOPIC.match(raw):
            if not match[1].strip():
                return []
            current = [(match[1] + match[2]).strip()]
            topics.append(current)
        elif current and (child := SUBPOINT.match(raw)):
            point = child[1].replace("**", "").strip()
            if not point or (ROLE.match(point) and ("｜" in point or "|" in point)):
                return []
            current.append(point)
        elif not topics and (
            line.startswith("#")
            or (i == 0 and MARKER.search(line[:150]) and not START.match(line) and not ROLE.match(line))
        ):
            continue
        elif START.match(line) or ROLE.match(line) or "｜" in line or "|" in line:
            # A flat or mixed digest still uses the general Markdown parser.
            return []
        else:
            current = None
    if not topics or any(len(group) < 2 for group in topics):
        return []
    return topics if fields else ["｜".join(group) for group in topics]


_SECTION = re.compile(
    r"^#{2,4}\s+(?:[一二三四五六七八九十百〇零\d]{1,6}\s*[、.．)）]\s*)?"
    r"[^｜|:：()（）]{1,48}[（(]\s*(?:共\s*)?\d{1,6}\s*条(?:\s*[,，、；;]\s*[^｜|()（）]{1,32})?\s*[）)]\s*$"
)
_OVERVIEW = re.compile(r"^#{2,4}\s+(?:日报|今日|本期)?(?:总览|概览|速览|导读)\s*$")
_SUMMARY_FIELD = re.compile(r"^[-+*•]\s+([^：:｜|]{1,16})[：:]")
_DISPATCH = re.compile(r"^(?:本期|今日|本次|今天).{0,20}\d+\s*条.{0,35}(?:分批|分次|先发|先推).{0,12}$")


def _section_headers(lines):
    sections = set()
    next_line = ""
    for i in range(len(lines) - 1, -1, -1):
        line = lines[i].strip().replace("**", "")
        if not line:
            continue
        if _SECTION.fullmatch(line) and ROLE.match(next_line) and re.search(r"[｜|]", next_line):
            sections.add(i)
        next_line = START.sub("", line).strip()
    return sections


def sectioned(text):
    return "##" in text and "条" in text and bool(_section_headers(text.splitlines()))


def section_lines(lines):
    """Drop layout only when the next block proves a counted section has real children."""
    sections = _section_headers(lines)
    if not sections:
        return None
    # An overview is report metadata only when it is an explicitly labelled
    # list of fields before the first section. Preserve independent headlines.
    first = min(sections)
    result = list(lines)
    for i in sections:
        result[i] = ""
    before = [i for i in range(first) if lines[i].strip()]
    metadata = False
    for i in reversed(before):
        line = lines[i].strip().replace("**", "")
        if _OVERVIEW.fullmatch(line):
            if not metadata:
                break
            for j in before:
                if j >= i or _DISPATCH.fullmatch(lines[j].strip()):
                    result[j] = ""
            break
        field = _SUMMARY_FIELD.match(line)
        if not field or ROLE.match(line[field.start(1) :]) or re.search(r"[｜|]", line):
            break
        if re.search(r"覆盖时间|时间窗|统计(时|口径|范围)|收录范围|采集范围|分类统计", field[1]):
            metadata = True
    return result


def blocks(text):
    lines = text.splitlines()
    if "##" in text and "条" in text:
        lines = section_lines(lines) or lines
    grouped = grouped_topics(lines)
    if grouped:
        yield from grouped
        return
    block = []
    for line in lines:
        line = line.strip().replace("**", "")
        if (
            not line
            or line.startswith("# ")
            or INTRO.fullmatch(line)
            or (
                not block
                and MARKER.search(line[:40])
                and len(line) < 65
                and not ROLE.match(line)
                and not START.match(line)
            )
        ):
            if block:
                yield "｜".join(block)
                block = []
            continue
        if START.match(line) or ROLE.match(line):
            if block:
                yield "｜".join(block)
            block = []
        line = START.sub("", line).strip()
        if line:
            block.append(line)
    if block:
        yield "｜".join(block)


_ANCHOR = re.compile(r"\[([^\[\]]*)\]\(\)")
_REFERENCE = re.compile(
    r"(?<![^\s。！？：:｜|])\[(?:原文|查看原文|原文链接|来源|链接)\]\(\)(?=\s*(?:[｜|]|$))"
)


def labeled(plain):
    """Use the same leading warning and role for attribution and desktop reading."""
    role = ROLE.match(plain)
    label = role[1].replace(" ", "") if role else ""
    plain = ROLE.sub("", plain).strip("｜ |")
    # A self-reported source must never override an adjacent warning.
    # Parse extra leading labels only when they contain a warning.
    if role:
        pos = 0
        while nested := ROLE.match(plain[pos:]):
            pos += nested.end()
            if nested[1] in REVIEW:
                if label not in REVIEW:
                    label = nested[1]
                plain = plain[pos:].strip("｜ |")
                break
    return label, plain


# Apply this to a whole delivery field before forming the 360-character excerpt.
# Do not edit the parent report, strip code examples from prose, or treat
# technical terms / an occasional replacement character as corruption.
_MACHINE_LINE = re.compile(
    r"^(?:\d{4}-\d\d-\d\d[ T]\d\d:\d\d:\d\d(?:[.,]\d+)?(?:Z|[+-]\d\d:?\d\d)?\s+"
    r"(?:DEBUG|INFO|WARNING|WARN|ERROR|TRACE)\b.*\w+=\S+"
    r"|(?:\\u[0-9a-fA-F]{4}){4,}\s*$|data:[\w.+-]+/[\w.+-]+;base64,[A-Za-z0-9+/]{32,}={0,2}\s*$)"
)
_MOJIBAKE = re.compile(r"[ÃÂâãäåæçèé][\x80-\xbf“”‘’–—€˜™šŒ›œžŸƒ]")


def _non_story(field):
    if quality.agent_mail(field) or quality.work_request(field) or quality.coordination(field):
        return True
    value = re.sub(r"^(?:原文|正文|摘要|摘录|data)\s*[:：]\s*", "", field, count=1)
    if _MACHINE_LINE.match(value):
        return True
    if value.count("\ufffd") >= 3 and value.count("\ufffd") * 12 >= len(value):
        return True
    if len(value) >= 8 and _MOJIBAKE.search(value):
        hits = len(_MOJIBAKE.findall(value))
        if hits >= 3 and hits * 6 >= len(value):
            return True
    if value.startswith(("{", "[")) and value.endswith(("}", "]")):
        try:
            return isinstance(json.loads(value), (dict, list))
        except (ValueError, RecursionError):
            # Ordinary bracketed headlines are not machine records.
            return False
    return False


def _item(plain, url, stamp, now, *, clocks=True):
    original = plain
    if not plain or len(plain) < 4 or private_text(plain) or quality.envelope(plain):
        return None
    label, plain = labeled(plain)
    channel = next((k for k, v in CHANNEL.items() if label in v.split()), "unknown")
    fields = [x.strip() for x in re.split(r"[｜|]", plain) if x.strip()]
    facts = {}
    content = []
    published = stamp
    stated = False
    timed = False
    time_field = None
    if clocks and ":" in plain:
        candidates = [v.removeprefix("发布时间：").removeprefix("发布日期：") for v in fields]
        stamps = [v for v in candidates if CLOCK.fullmatch(v) or DATE.fullmatch(v)]
        if len(stamps) == 1 and CLOCK.fullmatch(stamps[0]):
            try:
                when = clock_stamp(stamps[0])
                if when <= now:
                    time_field = stamps[0]
                    published, stated, timed = when, True, True
            except ReadIssue:
                pass  # Retain invalid text as supplied, with no claim that it states a time.
    for value in fields:
        if timed and value.removeprefix("发布时间：").removeprefix("发布日期：") == time_field:
            continue
        fact = re.fullmatch(r"([^:：]{1,5})[:：]\s*(.+)", value)
        if fact and fact[1] in FIELDS:
            facts[FIELDS[fact[1]]] = fact[2][:240]
        elif DATE.fullmatch(value.removeprefix("发布日期：")):
            try:
                when = report_time(value, 0)
                if when <= now:
                    published, stated = when, True
                else:
                    channel = "unknown"
            except ReadIssue:
                channel = "unknown"
        elif value not in ("原文", "来源", "链接", "原文：", "来源：", "链接："):
            content.append(value)
    if not content or any(_non_story(field) for field in content):
        return None
    if label in REVIEW:
        content[0] = "【" + label + "】" + content[0]
    title = content[0][:200]
    excerpt = " ".join(content[1:]) or facts.get("result") or content[0]
    if len(excerpt) > 360:
        excerpt = excerpt[:359] + "…"
    if quality.noise(title) or quality.noise(excerpt):
        return None
    return Item(
        title,
        excerpt,
        channel,
        url,
        facts,
        published,
        stated,
        stated_time=timed,
        prior_time=_item(original, url, stamp, now, clocks=False) if timed else None,
    )


def resolved_parts(text, stamp, now):
    """Pair each parsed item with its untruncated block, in source order."""
    if INJECTION.search(text) or private_text(text) or instructions(text):
        return
    for position, block in enumerate(blocks(text), 1):
        links = LINK.findall(block)
        url = public_link(links[0].rstrip(".,;")) if len(links) == 1 else ""
        stripped = LINK.sub("", block)
        # A link can carry a negation, quantity or model variant. Preserve its
        # visible words even when the destination is unsuitable as a source.
        plain = _ANCHOR.sub(r"\1", _REFERENCE.sub("", stripped)).strip("｜ |")
        item = _item(plain, url, stamp, now)
        if not item:
            continue
        if "]()" in stripped:
            # Only deletion checks may consult the old rendering. It cannot
            # supply the text of an article or prove the words of a source.
            previous = stripped.replace("]() ", "] ").strip("｜ |")
            previous = re.sub(r"\[[^\]]{0,12}\]\(\)", "", previous).strip()
            if previous != plain:
                item = replace(item, prior_anchor=_item(previous, url, stamp, now))
        yield position, plain, item


def parts(text, stamp, now):
    return [item for _, _, item in resolved_parts(text, stamp, now)]


def projection_parts(text, stamp, now):
    """Only on intake, retain the old flat identities of a newly grouped story."""
    if not isinstance(text, str) or "**" not in text:
        return parts(text, stamp, now)
    lines = text.splitlines()
    if MARKER.search(lines[0][:150]) and not NUMBERED_TOPIC.match(lines[0]):
        return parts(text, stamp, now)
    groups = grouped_topics(lines, fields=True)
    if not groups:
        return parts(text, stamp, now)
    projected = []
    for position, _, item in resolved_parts(text, stamp, now):
        # The old parser took each headline and indented bullet separately.
        # Keep each field intact, including any original separators and links.
        prior = "\n".join("- " + field for field in groups[position - 1])
        projected.append(replace(item, prior_fragments=tuple(parts(prior, stamp, now))))
    return projected
