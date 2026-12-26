"""Local project evidence. No transcript text, commands, locations or session IDs in the output."""

import json
import os
import re
import sqlite3
import subprocess
import time
from collections import defaultdict
from contextlib import closing
from pathlib import Path

from pydantic import ValidationError

from app.models.library import now_ms
from app.schemas.library import Progress
from app.schemas.workspace import STAGE, Activity, Counts, Facts, allowed_transition
from app.services.research import digest, normalized, timestamp
from app.tools.conversations import local_location, no_links, require_orca_index
from app.tools.documents import ReadIssue, private_text
from app.tools.progress_text import UPDATE_KEYS, declared_time, progress_rows, visible_lines

COLUMNS = {
    "项目": "name",
    "项目名": "name",
    "项目名称": "name",
    "name": "name",
    "project": "name",
    "阶段": "stage",
    "当前阶段": "stage",
    "项目阶段": "stage",
    "stage": "stage",
    "上次停在": "last",
    "进度摘要": "last",
    "下一步": "next_step",
    "下一步行动": "next_step",
    "next_step": "next_step",
    "项目方向": "direction",
    "方向": "direction",
    "目标": "direction",
    "期限": "due",
    "截止日": "due",
    "截止日期": "due",
    "deadline": "due",
    "due": "due",
    "风险": "risk",
    "risk": "risk",
    **dict.fromkeys(UPDATE_KEYS, "updated"),
}
RUNTIME_NAMES = {
    "codex": "Codex",
    "deepseek": "DeepSeek Harness",
    "dsh": "DeepSeek Harness",
    "deepseek-harness": "DeepSeek Harness",
    "deepseek_harness": "DeepSeek Harness",
    "claude": "Claude Code",
    "claude-code": "Claude Code",
    "gemini": "Gemini",
    "qwen": "通义",
}
STATE = {
    "待开工": "not_started",
    "做中": "doing",
    "等验收": "checking",
    "自检没过": "failed",
    "已完成": "completed",
    "完成": "completed",
}
STAMP = r"\d{4}-\d{2}-\d{2}"
PHASE = r"阶段[0-9]+(?:-[0-9]+)?"
NO_DATA = {
    "",
    "无",
    "未定",
    "无明确期限",
    "待定",
    "暂未明确",
    "待核对",
    "暂无",
    "未提供",
    "待补充",
    "待填写",
    "...",
    "示例",
}
UNKNOWN_DUE = re.compile(
    r"(?:未知|待定|未定|未提供|[暂尚]?未(?:确定|明确)|暂?无(?:明确期限|期限|截止日期?)?)[。！？]?"
)
# Only assignments in handoff fields. Unicode punctuation can delimit a label,
# and a short value is still sensitive. Prose about a credential is not a label.
HANDOFF_CREDENTIAL = re.compile(
    r"(?<!\w)(?:(?:数据库|账号|账户|用户|登录|管理员|系统|邮箱|访问|接口|db|database|api)[ _-]?)?"
    r"(?:密码|口令|密钥|邀请码|令牌|私钥|password|authorization|(?:api|private)[ _-]?key|"
    r"(?:access[ _-]?|refresh[ _-]?)?token)\s*[:：=＝]\s*\S",
    re.I,
)
LOCAL_CLI = Path("/Applications/Orca.app/Contents/Resources/bin/orca")


def identity(scope):
    return digest("workspace-product-v1", scope.mode, scope.workspace, scope.product)


def safe_line(value):
    if (
        len(value) > 1800
        or private_text(value)
        or re.search(
            r"(?i)[\x00-\x1f<>]|(?:https?|file)://|/(?:Users|home|private|etc|tmp)/|"
            r"(?:^|\s)~[/\\]|(?i:\b(?:access[_ -]?key|token|password|api[_ -]?key)\s*[:=])",
            value,
        )
    ):
        raise ReadIssue("sensitive")
    return value


def clean(value):
    # Keep link text, never targets or markup. No HTML rendering.
    value = re.sub(r"\[([^\[\]]{1,250})\]\([^()\n]{0,800}\)", r"\1", value)
    value = safe_line(value.replace("**", "").replace(" ", " ").strip(" *\t\r"))
    if HANDOFF_CREDENTIAL.search(value):
        raise ReadIssue("sensitive")
    return value


def section(text, expected, *, handoff_limit=None):
    fields = {}
    rows = progress_rows(
        text, expected, require_current=True, clean_name=clean, handoff_limit=handoff_limit
    )
    for raw_key, raw_value in rows:
        key = COLUMNS.get(raw_key.strip().casefold())
        if not key:
            continue
        value = clean(raw_value)
        if key in fields and fields[key] != value:
            raise ReadIssue("invalid_text")
        fields[key] = value
    if "name" in fields and normalized(fields.pop("name")) != normalized(expected):
        raise ReadIssue("wrong_project")
    return fields


def process_status(flow, history, now):
    return _workflow(flow, history, now, set())[:4]


def _workflow(flow, history, now, rejected):
    if not flow:
        return "", "unknown", "", "", ""
    stages = re.findall(r"(?m)^阶段=([^\r\n]*)\r?$", flow)
    markers = re.findall(r"(?m)^状态=([^\r\n]*)\r?$", flow)
    if (
        len(stages) != 1
        or (stages[0] != "完成" and not STAGE.fullmatch(stages[0]))
        or len(markers) != 1
        or markers[0] not in STATE
    ):
        raise ReadIssue("invalid_text")
    phase, state = stages[0], STATE[markers[0]]
    stamp = ""
    latest = set()
    correction = None
    pattern = re.compile(rf"({STAMP} \d\d:\d\d)\s+({PHASE}) 验收通过\s+→\s+({PHASE}|完成)")
    reset = re.compile(rf"({STAMP} \d\d:\d\d)\s+手动校正到 ({PHASE}|完成)")
    for line in visible_lines(history):
        hit = pattern.fullmatch(line)
        if not hit:
            moved = reset.fullmatch(line)
            if moved and moved[1] == stamp:
                correction = moved.groups()
            continue
        if not allowed_transition(hit[2], hit[3]):
            if len(hit[2]) <= 26 and STAGE.fullmatch(hit[2]):
                rejected.add((hit[2], hit[1]))
            continue
        when = timestamp(hit[1])
        if not when or when > now:
            raise ReadIssue("invalid_text")
        # A correction is not a pass. It can only separate two sets of
        # events in the same minute when followed by an actual pass.
        if hit[1] > stamp or correction == (hit[1], hit[2]):
            latest.clear()
            stamp = hit[1]
        if hit[1] == stamp:
            latest.add((hit[2], hit[3]))
            correction = None
    if len(latest) > 1:
        # Manager timestamps have minute precision. Resolve only a single
        # unbranched path. Legal edges advance, so cycles are impossible.
        starts = {origin for origin, _ in latest}
        ends = {target for _, target in latest}
        if len(starts) == len(ends) == len(latest):
            latest = {edge for edge in latest if edge[1] not in starts}
    if len(latest) != 1:
        return phase, state, "", "", ""
    accepted, destination = latest.pop()
    return phase, state, accepted, stamp, destination


# These are spellings in a human-written heading only. The workflow and
# acceptance history above still require their exact machine-written syntax.
_HEADING_CHARS = str.maketrans("０１２３４５６７８９－–‑．", "0123456789---.")


def _template_caption(caption, opening):
    # The template's closing parenthesis can precede or follow the caption.
    # Remove only the one paired with the opening consumed by the stage label.
    if not opening:
        return caption
    closing = "）" if opening == "（" else ")"
    depth = 1
    for i, char in enumerate(caption):
        if char == opening:
            depth += 1
        elif char == closing:
            depth -= 1
            if depth == 0:
                return (caption[:i] + caption[i + 1 :]).strip()
    return caption


def _stage_heading(value):
    """Read the leading stage and its caption together, preserving the caption's spelling."""
    if re.match(r"^(?:流程)?已?完成(?:$|[\s（(·，])", value):
        return "完成", ""
    text = value
    wrapped = re.match(r"(阶段\s*)?(?:`([^`]+)`|【([^】]+)】)", value)
    if wrapped:
        text = (wrapped[1] or "") + (wrapped[2] or wrapped[3]).strip() + value[wrapped.end() :]
    # Translation is one-to-one so match offsets still address the original text.
    number = text.translate(_HEADING_CHARS)
    combined = re.match(r"(阶段|第)?\s*([0-9]+)\s*([.‐—−-])\s*([0-9]+)(?!\d|[.-]\d)", number)
    if combined:
        prefix, major, separator, minor = combined.groups()
        caption = text[combined.end() :].lstrip()
        if prefix == "第":
            if not caption.startswith("阶段"):
                return "", value
            caption = caption.removeprefix("阶段")
        elif not prefix and (separator != "-" or re.match(r"页(?:$|[\s，,。；：、（(])", caption)):
            # A bare decimal or range may refer to a version or page numbers.
            return "", value
        return f"阶段{major}-{minor}", caption.lstrip(" ·，,、-")
    main = re.match(r"(?:阶段\s*)?([0-9]+)(?=\s|$|[（(])", number)
    if not main:
        return "", value
    # The project template also writes “2 后端 MVP（第 6 阶段，核对）”.
    part = re.match(
        r"[^（(，,。；;]*?([（(]\s*|\s+)第\s*([0-9]+)\s*阶段[，,、\s]*", number[main.end() :]
    )
    if part and main[1] in {"2", "3"}:
        caption = text[main.end() + part.end() :].strip()
        return f"阶段{main[1]}-{part[2]}", _template_caption(caption, part[1].strip())
    return "阶段" + main[1], text[main.end() :].lstrip(" ·，,、-")


def phase_of(value):
    return _stage_heading(value)[0]


def missing_step(value):
    return all(part.strip().rstrip("。！？!?…；; ") in NO_DATA for part in re.split("[／/]", value))


def parse_facts(name, summary, flow="", history="", *, modified=0, now=None, handoff_limit=None):
    now = now or now_ms()
    try:
        data = section(summary, name, handoff_limit=handoff_limit)
        rejected = set()
        phase, state, accepted, stamp, destination = _workflow(flow, history, now, rejected)
        clock = declared_time(data["updated"]) if "updated" in data else modified
        raw = data.pop("updated", "")
        if not clock or clock > now + 300000:
            raise ReadIssue("invalid_text")
        direction = data.pop("direction", "")
        last = data.pop("last", "")
        values = {k: v for k, v in data.items() if v not in NO_DATA}
        # Only omit a whole placeholder after checking the source and aliases.
        # Keep actual date strings intact for strict calendar validation.
        if "due" in values and UNKNOWN_DUE.fullmatch(values["due"]):
            del values["due"]
        # An explicit blank or unknown step takes precedence over the summary.
        step_declared = "next_step" in data
        if step_declared and missing_step(data["next_step"]):
            values.pop("next_step", None)
        if not values and not last and not direction:
            raise ReadIssue("no_fields")
        conflicts = []
        stage = values.get("stage", "")
        title_phase, title = _stage_heading(stage)
        # The workflow ends at a sentinel, not a new numbered phase. A
        # matching final transition explains an unchanged last-stage heading.
        final_heading = phase == destination == "完成" and title_phase == accepted and bool(accepted)
        if final_heading:
            values.clear()
        elif phase and title_phase and phase != title_phase:
            conflicts.append("stage")
            values.pop("stage", None)
            # A mismatched header can also describe the wrong iteration's next step.
            for field in ("next_step", "due", "risk"):
                if field in values:
                    conflicts.append(field)
                    values.pop(field)
        elif phase and phase != "完成":
            values["stage"] = phase.replace("阶段", "阶段 ") + (" · " + title if title else "")
        if not final_heading and not conflicts and not step_declared:
            action = re.search(r"(?:^|[。；， ])下一步[ \t：:为是]+(.+)$", last)
            if action and not missing_step(action[1]):
                values["next_step"] = action[1].strip()
        origins = {
            k: "项目状态 · "
            + {"stage": "当前阶段", "next_step": "下一步", "due": "截止日期", "risk": "风险"}[k]
            for k in values
        }
        if "stage" in values and phase:
            origins["stage"] = "流程状态与项目状态"
        if "next_step" in values and not step_declared:
            origins["next_step"] = "项目状态 · 上次停在"
        facts = Facts(
            direction=direction,
            last=last,
            updated=raw[:10],
            phase=phase,
            recorded_phase=title_phase,
            state=state,
            accepted=accepted,
            accepted_on=stamp,
            accepted_to=destination,
            progress=Progress.model_validate(values),
            origins=origins,
            conflicts=conflicts,
            clock=clock,
        )
        facts._invalid_events = rejected
        return facts
    except (KeyError, TypeError, ValueError, ValidationError):
        raise ReadIssue("invalid_text") from None


def summarize_sessions(rows, *, workspace_match=False, notices=()):
    seen = defaultdict(dict)
    flags = list(notices)
    for n, (runner, session, direct) in enumerate(rows):
        if n >= 10000:
            flags.append("partial")
            break
        if (
            not isinstance(runner, str)
            or not isinstance(session, str)
            or not session.strip()
            or len(session) > 256
        ):
            flags.append("partial")
            continue
        engine = RUNTIME_NAMES.get(runner.lower(), "其他执行器")
        # A mirror and its originating runner refer to one logical session.
        key = digest(runner.casefold() if engine == "其他执行器" else engine, session)
        seen[engine][key] = bool(direct) or seen[engine].get(key, False)
    counts = [
        Counts(engine=k, sessions=len(v), direct=sum(v.values())) for k, v in sorted(seen.items())
    ]
    if any(x.sessions > x.direct for x in counts):
        flags.append("scope_only")
    return Activity(workspace_match=workspace_match, runners=counts, notices=list(dict.fromkeys(flags)))


def session_inventory(path, workspace, product, *, match=False, busy=False):
    """Use only the existing, enabled local index. Read checkpointed pages without touching WAL."""
    no_links(path)
    if not path.is_file() or path.stat().st_nlink != 1:
        raise ReadIssue("unreadable")
    wal = path.with_name(path.name + "-wal")
    if wal.is_symlink():
        raise ReadIssue("unsafe_file")
    pending = busy or (wal.is_file() and wal.stat().st_size > 32)
    until = time.monotonic() + 1.8
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True, timeout=1)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 1000000)
        db.set_progress_handler(lambda: int(time.monotonic() > until), 1000)
        kind = db.execute("SELECT type FROM sqlite_master WHERE name='sessions'").fetchone()
        if not kind or kind[0] != "table":
            raise ReadIssue("unreadable")
        rows = db.execute(
            """SELECT agent,session_id,CAST(cwd=? OR substr(cwd,1,length(?))=? AS INTEGER)
                       FROM sessions WHERE cwd=? OR cwd=? OR substr(cwd,1,length(?))=?
                       ORDER BY id DESC LIMIT 10001""",
            (
                str(product),
                str(product) + "/",
                str(product) + "/",
                str(workspace),
                str(product),
                str(product) + "/",
                str(product) + "/",
            ),
        )
        return summarize_sessions(
            rows, workspace_match=match, notices=["index_busy"] if pending else []
        )


def orca_matches(root, expected):
    # Always use the installed, fixed CLI. Never run a command from a workspace, browser or document.
    if not LOCAL_CLI.is_file():
        return False
    env = {k: os.environ[k] for k in ("HOME", "PATH", "USER", "LANG", "TMPDIR") if k in os.environ}
    try:
        reply = subprocess.run(
            [str(LOCAL_CLI), "worktree", "current", "--environment", "local", "--json"],
            cwd=root,
            env=env,
            timeout=3,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=True,
            stdin=subprocess.DEVNULL,
        )
        w = json.loads(reply.stdout)["result"]["worktree"]
        return w["path"] == str(root) and normalized(w.get("displayName", "")) == normalized(expected)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, subprocess.SubprocessError):
        return False


def local_activity(workspace, product):
    try:
        busy = require_orca_index()
        match = orca_matches(workspace, product.name)
        return session_inventory(local_location("orca"), workspace, product, match=match, busy=busy)
    except (OSError, sqlite3.Error, ReadIssue) as exc:
        reason = "index_off" if getattr(exc, "code", "") == "index_off" else "unavailable"
        return Activity(notices=[reason])
