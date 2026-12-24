"""Local project evidence. No transcript text, commands, locations or session IDs in the output."""

import json
import os
import re
import sqlite3
import subprocess
import time
from collections import defaultdict
from contextlib import closing
from datetime import date
from pathlib import Path

from pydantic import ValidationError

from app.models.library import now_ms
from app.schemas.library import Progress
from app.schemas.workspace import Activity, Counts, Facts
from app.services.research import digest, normalized, timestamp
from app.tools.conversations import local_location, no_links, require_orca_index
from app.tools.documents import ReadIssue, private_text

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
    "最近更新": "updated",
    "更新时间": "updated",
    "更新日期": "updated",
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
    "做中": "doing",
    "等验收": "checking",
    "自检没过": "failed",
    "已完成": "accepted",
    "完成": "accepted",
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
    return safe_line(value.replace("**", "").replace(" ", " ").strip(" *\t\r"))


def section(text, expected):
    text = text.lstrip("\ufeff")
    title = re.search(r"(?m)^#\s+(.+?)\s*[·｜|]\s*项目状态\s*$", text.split("\n", 1)[0])
    if title and normalized(clean(title[1])) != normalized(expected):
        raise ReadIssue("wrong_project")
    header = re.search(r"(?m)^##[ \t]+(?:当前阶段|当前状态|当前进度|项目进展)[ \t]*\r?$", text)
    if not header:
        raise ReadIssue("no_fields")
    prefix = text[: header.start()]
    if re.search(r"(?m)^##\s", prefix):
        raise ReadIssue("invalid_text")
    body = re.split(r"(?m)^#{1,2}[ \t]+", text[header.end() :], maxsplit=1)[0]
    fields = {}
    if re.search(r"(?m)^[ \t]*(?:~{3}|\x60{3})", body):
        raise ReadIssue("invalid_text")
    for line in body.splitlines():
        m = re.fullmatch(r"\s*(?:[-*]\s+)?(?:\*\*)?([^：:*\n]{1,18}?)(?:\*\*)?\s*[:：]\s*(.*)", line)
        if not m:
            continue
        key = COLUMNS.get(m[1].strip().casefold())
        if not key:
            continue
        value = clean(m[2])
        if key in fields and fields[key] != value:
            raise ReadIssue("invalid_text")
        fields[key] = value
    if "name" in fields and normalized(fields.pop("name")) != normalized(expected):
        raise ReadIssue("wrong_project")
    return fields


def process_status(flow, history, now):
    if not flow:
        return "", "unknown", "", ""
    stages = re.findall(r"(?m)^阶段=(" + PHASE + r"|完成)\r?$", flow)
    markers = re.findall(r"(?m)^状态=([^\r\n]+)\r?$", flow)
    if len(stages) != 1 or len(markers) != 1 or markers[0] not in STATE:
        raise ReadIssue("invalid_text")
    phase, state = stages[0], STATE[markers[0]]
    accepted = stamp = ""
    pattern = re.compile(
        r"(" + STAMP + r" \d\d:\d\d)\s+(" + PHASE + r") 验收通过\s+→\s+(?:" + PHASE + r"|完成)\s*$"
    )
    for line in history.splitlines():
        hit = pattern.fullmatch(line)
        if not hit:
            continue
        when = timestamp(hit[1])
        if not when or when > now + 300000:
            raise ReadIssue("invalid_text")
        if not stamp or hit[1] >= stamp:
            stamp, accepted = hit[1], hit[2]
    return phase, state, accepted, stamp


def phase_of(value):
    combined = re.match(r"(?:阶段\s*)?([0-9]+)\s*[-－]\s*([0-9]+)(?!\d)", value)
    if combined:
        return f"阶段{combined[1]}-{combined[2]}"
    main = re.match(r"(?:阶段\s*)?([0-9]+)(?:\s+|$|[（(])", value)
    if not main:
        return ""
    part = re.search(r"第\s*(\d+)\s*阶段", value)
    return "阶段" + main[1] + ("-" + part[1] if part else "")


def parse_facts(name, summary, flow="", history="", *, modified=0, now=None):
    now = now or now_ms()
    try:
        data = section(summary, name)
        phase, state, accepted, stamp = process_status(flow, history, now)
        raw = data.pop("updated", "")
        if raw:
            if not re.fullmatch(
                STAMP + r"(?:[T ]\d\d:\d\d(?::\d\d(?:\.\d{1,6})?)?(?:Z|[+-]\d\d:\d\d)?)?", raw
            ):
                raise ReadIssue("invalid_text")
            date.fromisoformat(raw[:10])
        clock = timestamp(raw) if raw else modified
        if not clock or clock > now + 300000:
            raise ReadIssue("invalid_text")
        direction = data.pop("direction", "")
        last = data.pop("last", "")
        values = {k: v for k, v in data.items() if v not in NO_DATA}
        if not values and not last and not direction:
            raise ReadIssue("no_fields")
        conflicts = []
        stage = values.get("stage", "")
        title_phase = phase_of(stage)
        if phase and title_phase and phase != title_phase:
            conflicts.append("stage")
            values.pop("stage", None)
            # A mismatched header can also describe the wrong iteration's next step.
            for field in ("next_step", "due", "risk"):
                if field in values:
                    conflicts.append(field)
                    values.pop(field)
        elif phase and phase != "完成":
            title = re.sub(r"^.*?第\s*\d+\s*阶段[，,、\s]*", "", stage).strip("（）() ")
            title = re.sub(r"^(?:阶段\s*)?\d+(?:[-－]\d+)?[·\s，、-]*", "", title)
            values["stage"] = phase.replace("阶段", "阶段 ") + (" · " + title if title else "")
        if not conflicts and "next_step" not in values:
            action = re.search(r"(?:^|[。；， ])下一步[ \t：:为是]+(.+)$", last)
            if action and action[1].strip() not in NO_DATA:
                values["next_step"] = action[1].strip()
        origins = {
            k: "项目状态 · "
            + {"stage": "当前阶段", "next_step": "下一步", "due": "截止日期", "risk": "风险"}[k]
            for k in values
        }
        if "stage" in values and phase:
            origins["stage"] = "流程状态与项目状态"
        if "next_step" in values and not data.get("next_step"):
            origins["next_step"] = "项目状态 · 上次停在"
        return Facts(
            direction=direction,
            last=last,
            updated=raw[:10],
            phase=phase,
            recorded_phase=title_phase,
            state=state,
            accepted=accepted,
            accepted_on=stamp,
            progress=Progress.model_validate(values),
            origins=origins,
            conflicts=conflicts,
            clock=clock,
        )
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
