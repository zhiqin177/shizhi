"""Read explicitly enabled local stores only. No login, transcript export or remote client."""

import base64
import binascii
import json
import os
import shutil
import sqlite3
import subprocess
import time
from contextlib import closing
from pathlib import Path

from app.services.research import Message, digest, timestamp
from app.tools.documents import ReadIssue, direct_files, private_text, read_bytes, text_bytes

ORCA_INDEX = "Orca/ai-vault/session-search.sqlite"
GROK_CACHE = "Grok Bot/sand-client-persistence"
MAX_CACHE = 24 * 1024 * 1024
PER_SYNC = 120


def local_location(kind):
    root = Path.home() / "Library/Application Support"
    return root / {"orca": ORCA_INDEX, "grok": GROK_CACHE}[kind]


def require_orca_index():
    executable = "/Applications/Orca.app/Contents/Resources/bin/orca"
    if not Path(executable).is_file():
        executable = shutil.which("orca")
    if not executable:
        raise ReadIssue("unavailable")
    env = {
        key: os.environ[key] for key in ("HOME", "PATH", "USER", "LANG", "TMPDIR") if key in os.environ
    }
    try:
        child = subprocess.run(
            [executable, "search", "--index-status", "--environment", "local", "--json"],
            cwd="/",
            env=env,
            timeout=6,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=True,
        )
        status = json.loads(child.stdout)["result"]
        status = status.get("status", status) if isinstance(status.get("status"), dict) else status
        if status.get("enabled") is not True:
            raise ReadIssue("index_off" if status.get("enabled") is False else "unavailable")
        return status.get("phase") == "indexing"
    except (subprocess.SubprocessError, TypeError, AttributeError, ValueError, KeyError, OSError):
        raise ReadIssue("unavailable") from None


def no_links(path):
    if any(x.is_symlink() for x in (path, *path.parents)):
        raise ReadIssue("invalid_path")


def orca_batches(path, checkpoint, issue, active):
    """Only a checkpointed snapshot, with interruption, row and byte budgets."""
    if require_orca_index():
        issue("index_busy")
    no_links(path)
    if not path.is_file():
        raise ReadIssue("unreadable")
    if path.stat(follow_symlinks=False).st_nlink != 1:
        raise ReadIssue("unsafe_file")
    wal = Path(str(path) + "-wal")
    if wal.is_file() and not wal.is_symlink() and wal.stat().st_size > 32:
        issue("index_busy")
    try:
        deadline = time.monotonic() + 30
        with closing(
            sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True, timeout=2)
        ) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 2_000_000)
            db.set_progress_handler(lambda: int(time.monotonic() > deadline), 5000)
            rows = db.execute("""SELECT id,session_id,updated_at,message_count,content_hash
                              FROM sessions ORDER BY updated_at DESC,id DESC LIMIT 5001""")
            done = 0
            for index, (key, session, updated, count, content_hash) in enumerate(rows):
                if not active():
                    raise ReadIssue("paused")
                if not session:
                    issue("incompatible")
                    continue
                thread = digest("orca", session)
                signature = digest(updated, count, content_hash)
                if checkpoint.get(thread) == signature:
                    continue
                if index >= 5000 or done >= PER_SYNC:
                    issue("incomplete")
                    break
                messages = []
                seen_at = {}
                size = 0
                skipped = False
                cursor = db.execute(
                    """SELECT m.id,m.role,m.ts,m.text_truncated,
                       CASE m.role WHEN 'user' THEN f.user_text WHEN 'assistant' THEN f.assistant_text END
                       FROM messages m LEFT JOIN messages_fts f ON f.rowid=m.id
                       WHERE m.session_row_id=? AND m.role IN ('user','assistant')
                       ORDER BY m.id DESC LIMIT 3001""",
                    (key,),
                )
                for row, role, ts, truncated, text in cursor:
                    if not active():
                        raise ReadIssue("paused")
                    if len(messages) >= 3000 or size > 4_000_000:
                        issue("incomplete")
                        skipped = True
                        break
                    raw = text if isinstance(text, str) else ""
                    size += len(raw)
                    if not raw or truncated:
                        skipped = True
                    when = timestamp(ts)
                    # Index rowids may be reassigned when a conversation grows.
                    # The stable key is the session plus source time and prompt, not the answer.
                    base = digest(thread, ts, role, raw if role == "user" else None)
                    seen_at[base] = seen_at.get(base, 0) + 1
                    messages.append(
                        Message(
                            thread,
                            digest(base, seen_at[base]),
                            role,
                            raw,
                            when,
                            row,
                            complete=bool(raw and not truncated),
                        )
                    )
                if skipped:
                    issue("incomplete")
                done += 1
                yield thread, signature, messages
    except sqlite3.Error:
        raise ReadIssue("incompatible") from None


def logical_transcript(path):
    name = path.stem
    if path.suffix != ".blob" or not name.isascii() or len(name) > 240:
        return False
    try:
        table = base64.b32decode(name.upper() + "=" * (-len(name) % 8)).decode("utf-8")
    except (ValueError, UnicodeError, binascii.Error):
        return False
    return (
        table.startswith("sand.client.")
        and ".grok" in table
        and ".transcript." in table
        and not table.endswith(".transcript.image-sizes")
    )


def body_text(value) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        if value.get("type") not in (
            None,
            "text",
            "input_text",
            "output_text",
            "user",
            "assistant",
            "user_message",
            "assistant_message",
            "message",
            "human",
            "agent",
            "markdown",
        ):
            return ""
        for key in ("text", "content"):
            if key in value:
                return body_text(value[key])
    if isinstance(value, list):
        return "\n".join(body_text(item) for item in value[:100]).strip()
    return ""


def direct_delivery(row, namespace):
    """A native bot output is not a speaker in a conversation or an answer to a question."""
    message = row.get("message")
    if (
        "role" in row
        or "author" in row
        or "text" in row
        or "content" in row
        or not isinstance(message, dict)
        or message.get("type") != "text"
        or not isinstance(message.get("content"), str)
        or "role" in message
        or "author" in message
        or any(
            part.get("truncated")
            or part.get("complete", True) is not True
            or part.get("status") not in (None, "complete", "completed", "sent", "done")
            for part in (message, row)
        )
        or not all(
            isinstance(row.get(k), str) and 0 < len(row[k].strip()) <= 256 for k in ("id", "requestId")
        )
        or type(row.get("seq")) is not int
        or row["seq"] < 0
        or type(row.get("timestampMs")) is not int
        or row["timestampMs"] <= 10**11
    ):
        return None
    when = timestamp(row["timestampMs"])
    if not when:
        return None
    return Message(
        digest(namespace, "direct"),
        row["id"],
        "delivery",
        message["content"].strip(),
        when,
        row["seq"],
        row["requestId"],
    )


def extract_messages(rows, namespace, origin, fallback, issue, *, native_daily=False):
    if not isinstance(rows, list):
        raise ReadIssue("incompatible")
    if len(rows) > 15000:
        issue("incomplete")
    result = []
    for n, row in enumerate(rows[-15000:]):
        if not isinstance(row, dict):
            issue("incompatible")
            continue
        if native_daily and row.get("kind") == "send-message":
            delivery = direct_delivery(row, namespace)
            if delivery is not None:
                result.append(delivery)
            continue
        role = str(row.get("role", "")).lower()
        author = row.get("author")
        if isinstance(author, dict):
            kind = str(author.get("kind", "")).lower()
            if not role:
                role = kind
            if kind in {"tool", "system", "integration", "function", "developer", "service"}:
                continue
            if (kind in {"agent", "bot", "assistant", "model"} and role in ("human", "user")) or (
                kind in {"human", "user"} and role in ("assistant", "agent", "bot", "model")
            ):
                issue("incompatible")
                continue
        role = {"human": "user", "bot": "assistant", "agent": "assistant", "model": "assistant"}.get(
            role, role
        )
        if role not in ("user", "assistant") or row.get("kind") in (
            "tool",
            "event",
            "system",
            "thought",
            "reasoning",
            "tool_result",
        ):
            continue
        msg = row.get("message")
        if isinstance(msg, dict) and msg.get("type") in (
            "tool",
            "tool_call",
            "tool_result",
            "thinking",
            "reasoning",
            "event",
            "system",
        ):
            continue
        text = body_text(
            row.get("text")
            or row.get("content")
            or (msg.get("content") if isinstance(msg, dict) else msg)
        )
        ts = row.get("timestampMs") or row.get("timestamp") or row.get("ts") or row.get("created_at")
        when = timestamp(ts, fallback)
        thread = digest(
            namespace,
            row.get("session_id")
            or row.get("threadId")
            or row.get("conversationId")
            or row.get("session")
            or "single",
        )
        request = next(
            (
                row[k]
                for k in ("requestId", "request_id", "turn_id", "turnId")
                if row.get(k) is not None and row[k] != ""
            ),
            "",
        )
        if not isinstance(request, (int, str)) or isinstance(request, bool):
            request = ""
        ref = row.get("id") or row.get("entryId") or digest(ts, role, text, n if not ts else None)
        seq = row.get("seq", n)
        if not isinstance(seq, int) or isinstance(seq, bool):
            seq = n
        hint = row.get("project_hint", "")
        if (
            not isinstance(hint, str)
            or private_text(hint)
            or len(hint) > 100
            or any(c in hint for c in "\r\n\t")
        ):
            hint = ""
        complete = (
            bool(text)
            and row.get("complete") is not False
            and not row.get("truncated")
            and row.get("status")
            not in ("in_progress", "pending", "streaming", "error", "cancelled", "failed", "draft")
        )
        if not text:
            issue("incomplete")
        result.append(
            Message(thread, str(ref), role, text, when, seq, str(request), complete, hint.strip())
        )
    if rows and not result:
        issue("incompatible")
    return result


def parse_export(data, path, origin, namespace, stamp, issue, *, native_daily=False):
    try:
        text = text_bytes(data)
        if path.suffix.lower() == ".jsonl":
            rows = []
            for line in text.splitlines():
                if not line.strip():
                    continue
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    issue("invalid_text")
        else:
            doc = json.loads(text)
            if isinstance(doc, dict):
                data = doc.get("value", doc)
                rows = data.get("entries", data.get("messages")) if isinstance(data, dict) else None
            else:
                rows = doc
        return extract_messages(rows, namespace, origin, stamp, issue, native_daily=native_daily)
    except (ValueError, TypeError, RecursionError):
        raise ReadIssue("invalid_text") from None


def signature(path):
    stat = path.stat(follow_symlinks=False)
    return digest(
        stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns
    ), stat.st_mtime_ns // 1_000_000


def chat_batches(kind, path, checkpoint, issue, active, *, require_message_time=False):
    if kind == "orca":
        yield from orca_batches(path, checkpoint, issue, active)
        return
    no_links(path)
    origin = kind.split("_")[0]
    if kind == "grok":
        if not path.is_dir():
            raise ReadIssue("missing_cache")
        files = []
        try:
            for item in direct_files(path, 20000):
                if not active():
                    raise ReadIssue("paused")
                if logical_transcript(item):
                    files.append(item)
                if len(files) > 2000:
                    issue("incomplete")
                    break
        except ReadIssue as exc:
            if exc.code != "scan_limit":
                raise
            issue(exc.code)
        if not files:
            raise ReadIssue("missing_cache")
    else:
        files = [path]
    total = 0
    for item in files:
        if not active():
            raise ReadIssue("paused")
        try:
            key = digest(kind, item.name)
            sig, stamp = signature(item)
            if checkpoint.get(key) == sig:
                continue
            if total >= PER_SYNC:
                issue("incomplete")
                break
            total += 1
            raw = read_bytes(item, MAX_CACHE)
            if signature(item)[0] != sig:
                raise ReadIssue("changed")
            yield (
                key,
                sig,
                parse_export(
                    raw,
                    item,
                    origin,
                    key,
                    0 if require_message_time else stamp,
                    issue,
                    native_daily=kind == "grok" and require_message_time,
                ),
            )
        except ReadIssue as exc:
            issue(exc.code)
        except OSError:
            issue("unreadable")
