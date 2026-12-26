"""Read declared project fields, not the Markdown examples surrounding them."""

import re

from app.services.research import normalized, timestamp
from app.tools.documents import ReadIssue

CURRENT = {"当前阶段", "当前进度", "项目进展", "当前状态"}
IDENTITY = {"项目", "项目名", "项目名称", "project", "name"}
UPDATE_KEYS = ("最近更新", "更新日期", "更新时间", "updated_at")
DATE_TIME = re.compile(
    r"\d{4}-\d{2}-\d{2}(?:[T ]\d\d:\d\d(?::\d\d(?:\.\d{1,6})?)?(?:Z|[+-]\d\d:[0-5]\d)?)?"
)
HEADING = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+(.*?)|$)")
TITLE = re.compile(r"(.+?)\s*[·｜|]\s*项目状态")
FIELD = re.compile(r" {0,3}(?:[-*][ \t]+)?(?:\*\*)?([^：:*\n]{1,18}?)(?:\*\*)?\s*[:：]\s*(.*)")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
INDENTED = re.compile(r"^(?: {4}| {0,3}\t)")
HIDDEN = re.compile(r"<!--|<(pre|code)\b[^>]*>", re.I)
END = {
    "": re.compile("-->"),
    "pre": re.compile(r"</pre\s*>", re.I),
    "code": re.compile(r"</code\s*>", re.I),
}


def declared_time(value, *, allow_epoch=False):
    """A present, invalid field must never acquire a new date from the filesystem."""
    # Keep machine timestamps on the existing progress import path. Compact
    # calendar dates (including invalid ones) are not Unix seconds.
    if isinstance(value, str) and DATE_TIME.fullmatch(value):
        return timestamp(value)
    if allow_epoch and re.fullmatch(r"(?:\d{10}|\d{13})(?:\.\d+)?", str(value)):
        return timestamp(value)
    raise ReadIssue("invalid_text")


def visible_lines(text):
    """Hide comments, indented code and fenced blocks before interpreting headings."""
    for _, line in _visible_rows(text):
        yield line


def _visible_rows(text):
    """Keep original character offsets even for lines following hidden blocks."""
    fence = ""
    hidden_end = None
    body = text.lstrip("\ufeff")
    offset = len(text) - len(body)
    for line in body.splitlines(keepends=True):
        start_offset = offset
        offset += len(line)
        if fence:
            end = line.strip()
            if not INDENTED.match(line) and len(end) >= len(fence) and not end.strip(fence[0]):
                fence = ""
            continue
        if not hidden_end and (match := FENCE.match(line)):
            fence = match[1]
            continue
        parts = []
        pos = 0
        first_visible = None
        while pos < len(line):
            if hidden_end:
                close = hidden_end.search(line, pos)
                if not close:
                    break
                hidden_end = None
                pos = close.end()
            else:
                start = HIDDEN.search(line, pos)
                part = line[pos : start.start()] if start else line[pos:]
                if first_visible is None and part.strip():
                    # A hidden block can close on the same line as the next heading.
                    first_visible = pos
                parts.append(part)
                if not start:
                    break
                hidden_end = END[(start[1] or "").lower()]
                pos = start.end()
        visible = " ".join(parts).rstrip()
        if visible and not INDENTED.match(visible):
            yield start_offset + (first_visible or 0), visible
    if hidden_end or fence:
        raise ReadIssue("invalid_text")


def progress_rows(text, expected, *, require_current=False, clean_name=str.strip, handoff_limit=None):
    """Use direct fields of the current section, or a plain progress form when allowed."""

    def check_name(value):
        if normalized(clean_name(value.strip(" *\t"))) != normalized(expected):
            raise ReadIssue("wrong_project")

    plain, current = [], []
    area = "plain"
    found = previous_section = excluded_root = False
    for offset, line in _visible_rows(text):
        if handoff_limit is not None and offset > handoff_limit:
            raise ReadIssue("too_large")
        heading = HEADING.fullmatch(line)
        if heading:
            level = len(heading[1])
            label = (heading[2] or "").rstrip("#").strip(" *\t")
            # Only the three-file handoff stops before the ledger and historical body.
            # Keep identity headers and duplicate current headers for validation.
            if (
                handoff_limit is not None
                and level == 2
                and label not in CURRENT
                and label != "项目信息"
            ):
                break
            area = "other"
            if level == 1:
                excluded_root = bool(re.search(r"历史|示例|范例|废弃|作废|过期", label))
                title = TITLE.fullmatch(label)
                name_field = FIELD.fullmatch(label)
                if title:
                    check_name(title[1])
                    excluded_root = False
                elif name_field and name_field[1].strip().casefold() in IDENTITY:
                    check_name(name_field[2])
                if not found and not excluded_root:
                    area = "plain"
            elif level == 2 and not excluded_root:
                if label in CURRENT:
                    if found or (require_current and previous_section):
                        raise ReadIssue("invalid_text")
                    found = True
                    area = "current"
                elif label == "项目信息":
                    area = "identity"
                else:
                    previous_section = True
            elif not (found or previous_section or excluded_root) and label == "项目信息":
                area = "identity"
            # Any subheading ends the direct fields of its parent. A dated
            # example must not become a change just because it is nested.
            continue
        if area == "other":
            continue
        field = FIELD.fullmatch(line)
        if not field:
            continue
        key, value = field.groups()
        if key.strip().casefold() in IDENTITY:
            check_name(value)
        if area != "identity":
            (current if area == "current" else plain).append((key, value))
    else:
        # The last lines can be entirely hidden or blank, with no following heading.
        if handoff_limit is not None and len(text) > handoff_limit:
            raise ReadIssue("too_large")
    if require_current and not found:
        raise ReadIssue("no_fields")
    return current if found else plain
