"""Whitelisted file shapes used only by a live, confirmed source job."""

import io
import os
import re
import sqlite3
import stat
import time
from contextlib import closing
from pathlib import Path

import zstandard

from app.services.research import digest
from app.tools.conversations import MAX_CACHE, PER_SYNC, ResearchPages, no_links, signature, turn_pages
from app.tools.documents import ReadIssue, pinned_directory, read_bytes
from app.tools.transcripts import decoded, export_messages, json_lines, messages

ROOTS = {
    "codex_history": ".codex/sessions",
    "claude_history": ".claude/projects",
    "workbuddy_history": ".workbuddy/projects",
    "deepseek_history": ".dsh/sessions",
    "qwen_history": "Library/Application Support/QwenWorkCN/data/agents.db",
    "gemini_history": ".gemini/tmp",
}
UUID = r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}"
SCOPE = r"[^./][^/]{0,254}"
SHAPES = {
    "codex_history": (
        r"20\d\d",
        r"(?:0[1-9]|1[0-2])",
        r"(?:0[1-9]|[12]\d|3[01])",
        r"rollout-[0-9T_:\-.Z]+" + UUID + r"\.jsonl",
    ),
    "claude_history": (SCOPE, UUID + r"\.jsonl"),
    "workbuddy_history": (SCOPE, UUID + r"\.(?:jsonl|ndjson)"),
    "deepseek_history": (SCOPE, SCOPE, r"session\.v4\.jsonl\.zstd"),
    "gemini_history": (SCOPE, "chats", r"session-[a-zA-Z0-9_T.:-]+\.json"),
}
BUDGET = 128 * 1024 * 1024
QWEN_PAGE = 3000
ENTRY_LIMIT = 20000


def location(kind):
    return Path.home() / ROOTS[kind]


def enumerate_files(root, shape, active, issue):
    # Descriptor-pinned, bounded traversal of just the levels and names of the selected history.
    total = 0

    def walk(folder, level):
        nonlocal total
        active()
        fd = pinned_directory(folder)
        try:
            with os.scandir(fd) as entries:
                for node in entries:
                    total += 1
                    if total > ENTRY_LIMIT:
                        issue("scan_limit")
                        return
                    if total % 64 == 0:
                        active()
                    if not re.fullmatch(shape[level], node.name):
                        continue
                    if node.is_symlink():
                        issue("unsafe_file")
                        continue
                    item = folder / node.name
                    if level == len(shape) - 1:
                        if node.is_file(follow_symlinks=False):
                            yield item
                    elif node.is_dir(follow_symlinks=False):
                        yield from walk(item, level + 1)
                        if total > ENTRY_LIMIT:
                            return
        finally:
            os.close(fd)

    yield from walk(root, 0)


def codex_tail(path):
    # Large Codex timelines can include tool output and inline images. Bound RAM, flag any truncation.
    parent = pinned_directory(path.parent)
    try:
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(fd)
            if info.st_nlink != 1 or not stat.S_ISREG(info.st_mode):
                raise ReadIssue("unsafe_file")
            stream.seek(max(0, info.st_size - MAX_CACHE - 1))
            data = stream.read(MAX_CACHE + 1)
            return data.partition(b"\n")[2] if info.st_size > MAX_CACHE else data
    finally:
        os.close(parent)


def expand(raw):
    try:
        with zstandard.ZstdDecompressor(max_window_size=32 * 1024 * 1024).stream_reader(
            io.BytesIO(raw), read_across_frames=True
        ) as src:
            data = src.read(MAX_CACHE + 1)
        if len(data) > MAX_CACHE:
            raise ReadIssue("too_large")
        if not data:
            raise ReadIssue("history_format")
        return data
    except zstandard.ZstdError:
        raise ReadIssue("history_format") from None


def local_file(item, kind, namespace, stamp, issue):
    if kind == "codex_history" and item.stat(follow_symlinks=False).st_size > MAX_CACHE:
        issue("incomplete")
        data = codex_tail(item)
    else:
        data = read_bytes(item, MAX_CACHE)
    if kind == "gemini_history":
        turns = export_messages(data, item, namespace, stamp, issue)
    else:
        if kind == "deepseek_history":
            data = expand(data)
        turns = messages(
            json_lines(io.BytesIO(data), issue), kind.removesuffix("_history"), namespace, stamp, issue
        )
    if not turns:
        issue("history_format")
    return turns, len(data)


def batches(kind, path, checkpoint, issue, active):
    no_links(path)
    if kind == "qwen_history":
        yield from qwen(path, checkpoint, issue, active)
        return
    if not path.is_dir():
        raise ReadIssue("missing_history")
    candidates = []
    present = False
    for item in enumerate_files(path, SHAPES[kind], active, issue):
        present = True
        key = digest(kind, item.relative_to(path).as_posix())
        try:
            sig, stamp = signature(item)
        except OSError:
            issue("unreadable")
            continue
        if checkpoint.get(key) != sig:
            candidates.append((stamp, key, item, sig))
    if not present:
        raise ReadIssue("missing_history")
    spent = 0
    for i, (stamp, key, item, sig) in enumerate(sorted(candidates, reverse=True)):
        active()
        if i >= PER_SYNC or spent >= BUDGET:
            issue("scan_limit")
            break
        try:
            rows, amount = local_file(item, kind, key, stamp, issue)
            spent += amount
            if signature(item)[0] != sig:
                raise ReadIssue("changed")
            yield key, sig, rows
        except ReadIssue as exc:
            if exc.code in ("paused", "interrupted", "scan_limit"):
                raise
            issue(exc.code)
        except (OSError, UnicodeError):
            issue("unreadable")


def qwen(path, checkpoint, issue, active):
    """Only text parts of actual message rows from non-deleted chats, never settings or tool events."""
    if not path.is_file():
        raise ReadIssue("missing_history")
    if path.stat(follow_symlinks=False).st_nlink != 1:
        raise ReadIssue("unsafe_file")
    wal = path.with_name(path.name + "-wal")
    if not wal.is_symlink() and wal.is_file() and wal.stat().st_size > 32:
        issue("index_busy")
    signature_before, stamp = signature(path)
    deadline = time.monotonic() + 25
    try:
        with closing(
            sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True, timeout=2)
        ) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 2_000_000)
            db.set_progress_handler(lambda: int(time.monotonic() > deadline), 5000)
            for table, required in (
                (
                    "messages",
                    {
                        "id",
                        "sub_chat_id",
                        "chat_id",
                        "sequence",
                        "role",
                        "parts",
                        "updated_at",
                        "created_at",
                    },
                ),
                ("chats", {"id", "deleted_at"}),
            ):
                valid = db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
                ).fetchone()
                if not valid or not required.issubset(
                    {r[1] for r in db.execute("PRAGMA table_info(" + table + ")")}
                ):
                    raise ReadIssue("history_format")
            groups = db.execute("""SELECT m.chat_id,m.sub_chat_id,count(*),max(m.sequence),max(m.updated_at)
                FROM messages m JOIN chats c ON c.id=m.chat_id
                WHERE c.deleted_at IS NULL AND m.role IN ('user','assistant')
                GROUP BY m.chat_id,m.sub_chat_id ORDER BY max(m.updated_at) DESC LIMIT 5001""")
            count = 0
            used = 0
            present = False

            def read_turns(chat_id, sub_id, namespace, row_count):
                nonlocal used
                yielded = False
                for start in range(0, row_count, QWEN_PAGE):
                    active()
                    if start >= QWEN_PAGE * PER_SYNC:
                        raise ReadIssue("scan_limit")
                    cursor = db.execute(
                        """SELECT id,role,created_at,parts FROM messages
                           WHERE chat_id=? AND sub_chat_id IS ? AND role IN ('user','assistant')
                           ORDER BY sequence ASC,id ASC LIMIT ? OFFSET ?""",
                        (chat_id, sub_id, QWEN_PAGE, start),
                    )
                    rows = []
                    for i, (identifier, role, ts, parts) in enumerate(cursor):
                        if i % 32 == 0:
                            active()
                        if not isinstance(parts, (str, bytes)):
                            raise ReadIssue("incomplete")
                        used += len(parts)
                        if used > BUDGET:
                            raise ReadIssue("scan_limit")
                        try:
                            payload = decoded(parts)
                        except ReadIssue:
                            raise ReadIssue("incomplete") from None
                        if not isinstance(payload, (list, dict)):
                            raise ReadIssue("incomplete")
                        rows.append(
                            {"id": identifier, "role": role, "created_at": ts, "content": payload}
                        )
                    if (
                        len(rows) != min(QWEN_PAGE, row_count - start)
                        or signature(path)[0] != signature_before
                    ):
                        raise ReadIssue("changed")
                    for message in messages(rows, "qwen", namespace, stamp, issue, offset=start):
                        yielded = True
                        yield message
                if not yielded:
                    issue("history_format")
                if signature(path)[0] != signature_before:
                    raise ReadIssue("changed")

            for n, (chat, subchat, size, seq, updated) in enumerate(groups):
                active()
                present = True
                if n >= 5000 or count >= PER_SYNC or used >= BUDGET:
                    issue("scan_limit")
                    break
                key = digest("qwen", str(chat), str(subchat))
                sig = digest(key, size, seq, str(updated))
                if checkpoint.get(key) == sig:
                    continue
                count += 1
                events = read_turns(chat, subchat, key, size)
                yield key, sig, ResearchPages(turn_pages(events, issue))
            if not present:
                issue("missing_history")
    except sqlite3.Error:
        raise ReadIssue("history_format") from None
