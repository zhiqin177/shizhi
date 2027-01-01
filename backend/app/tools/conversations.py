"""Read explicitly enabled local stores only. No login, transcript export or remote client."""

import base64
import binascii
import io
import json
import os
import shutil
import sqlite3
import subprocess
import time
from array import array
from bisect import bisect_right
from collections import Counter, defaultdict
from collections.abc import Iterable
from contextlib import closing
from dataclasses import dataclass, replace
from pathlib import Path

from app.services.research import Message, digest, timestamp, usable_answer
from app.services.research_permissions import approval_event, assessment_event
from app.tools.documents import ReadIssue, direct_files, read_bytes, text_bytes
from app.tools.project_inventory import project_folders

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


ORCA_PAGE_ROWS = 3000
ORCA_PAGE_CHARS = 4_000_000
EXPORT_PAGE_ROWS = 15000
EXPORT_INDEX_LIMIT = 60_000


def _native_rows(db, session, active, *, descending):
    # Keyset scan of one immutable snapshot. Do not materialize a whole
    # session, or use an unbounded OFFSET when retrieving the next page.
    order, op = ("DESC", "<") if descending else ("ASC", ">")
    last = None
    while True:
        boundary = "" if last is None else f" AND m.id {op} ?"
        params = (session,) if last is None else (session, last)
        cursor = db.execute(
            f"""SELECT m.id,m.role,m.ts,m.text_truncated,
                  CASE m.role WHEN 'user' THEN f.user_text ELSE f.assistant_text END
                  FROM messages m LEFT JOIN messages_fts f ON f.rowid=m.id
                  WHERE m.session_row_id=? AND m.role IN ('user','assistant'){boundary}
                  ORDER BY m.id {order} LIMIT ?""",
            (*params, ORCA_PAGE_ROWS),
        )
        count = 0
        for row, role, ts, truncated, text in cursor:
            if not active():
                raise ReadIssue("paused")
            last = row
            count += 1
            yield row, role, ts, truncated, text if isinstance(text, str) else ""
        if count < ORCA_PAGE_ROWS:
            return


def _native_messages(db, session, thread, active, issue):
    # Preserve the original newest-first ordinal for equal prompts. On large
    # sessions retain only digest counts, then read complete turns forwards.
    # FTS rowids can change at reindexing and cannot be used as question IDs.
    counts = {}
    small = []
    size = 0
    for row, role, ts, truncated, raw in _native_rows(db, session, active, descending=True):
        if role == "user":
            base = digest(thread, ts, role, raw)
            if len(counts) >= ORCA_PAGE_ROWS * PER_SYNC and base not in counts:
                raise ReadIssue("scan_limit")
            counts[base] = counts.get(base, 0) + 1
        if small is not None:
            size += len(raw)
            if len(small) >= ORCA_PAGE_ROWS or size > ORCA_PAGE_CHARS:
                small = None
            else:
                small.append((row, role, ts, truncated, raw))

    rows = reversed(small) if small is not None else _native_rows(db, session, active, descending=False)
    for row, role, ts, truncated, raw in rows:
        if not raw or truncated:
            issue("incomplete")
        if role == "user":
            base = digest(thread, ts, role, raw)
            ref = digest(base, counts[base])
            counts[base] -= 1
        else:
            ref = str(row)
        yield Message(thread, ref, role, raw, timestamp(ts), row, complete=bool(raw and not truncated))


def turn_pages(messages, issue):
    """For ordered native histories without request IDs, never split a turn."""
    page = []
    size = 0
    turn = 0
    skipping = False
    for message in messages:
        role, raw = message.role, message.text
        if role == "user":
            turn = len(page)
            skipping = False
        elif skipping:
            continue
        if len(page) >= ORCA_PAGE_ROWS or size + len(raw) > ORCA_PAGE_CHARS:
            if turn:
                yield page[:turn]
                page = page[turn:]
                size = sum(len(m.text) for m in page)
                turn = 0
            if len(page) >= ORCA_PAGE_ROWS or size + len(raw) > ORCA_PAGE_CHARS:
                # A single oversize turn has no safe cut. Never promote a
                # partial answer as authoritative or attach it to the next user.
                issue("incomplete")
                if page and page[0].role == "user":
                    yield page[:1]
                page, size, skipping = [], 0, True
                continue
        page.append(message)
        size += len(raw)
    if page:
        yield page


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
                done += 1
                rows_for_session = _native_messages(db, key, thread, active, issue)
                yield thread, signature, ResearchPages(turn_pages(rows_for_session, issue))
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


MAX_BLOCKS = 100
UNFINISHED = ("in_progress", "pending", "streaming", "error", "cancelled", "failed", "draft")
UNFINISHED_EXPORT = ("partial", "interrupted", "generating", "incomplete", "truncated", "canceled")


def _unfinished(part, *, native_daily=False):
    status = part.get("status")
    return (
        part.get("complete") is False
        or bool(part.get("truncated"))
        or status in UNFINISHED
        or (not native_daily and status in UNFINISHED_EXPORT)
    )


def body_text(value, *, native_daily=False) -> str | None:
    """None means an incomplete block tree. Never salvage its prefix as research."""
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
        # A visible block marked as unfinished invalidates the entire text
        # tree. Never concatenate just its complete neighbours.
        if not native_daily and _unfinished(value):
            return None
        for key in ("text", "content"):
            if key in value:
                return body_text(value[key], native_daily=native_daily)
    if isinstance(value, list):
        if not native_daily and not 0 < len(value) <= MAX_BLOCKS:
            return None
        parts = []
        for item in value[:MAX_BLOCKS]:
            text = body_text(item, native_daily=native_daily)
            if text is None:
                return None
            parts.append(text)
        return "\n".join(parts).strip()
    # A null slot or a declared text block with no payload is a hole.
    # Explicitly non-text blocks above are still skipped.
    return "" if native_daily else None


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


def _events(numbered, namespace, fallback, issue, native_daily, basis=0, cuts=()):
    for n, row in numbered:
        if not isinstance(row, dict):
            issue("incompatible")
            continue
        if native_daily and row.get("kind") == "send-message":
            delivery = direct_delivery(row, namespace)
            if delivery is not None:
                yield n, delivery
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
        text = (
            body_text(
                row.get("text")
                or row.get("content")
                or (msg.get("content") if isinstance(msg, dict) else msg),
                native_daily=native_daily,
            )
            or ""
        )
        ts = row.get("timestampMs") or row.get("timestamp") or row.get("ts") or row.get("created_at")
        when = timestamp(ts)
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
        ref = row.get("id")
        if ref is None or ref == "":
            ref = row.get("entryId")
        anonymous = False
        if ref is None or ref == "":
            anonymous = role == "user" and request == "" and not when and not native_daily
            if anonymous and basis < 0:
                # A legacy truncated file changed before recovery. Its old
                # row positions are unknowable. Do not bypass suppressions.
                raise ReadIssue("unknown_pair")
            ref = digest(ts, role, text, n - basis if not ts else None)
        seq = row.get("seq", n)
        if not isinstance(seq, int) or isinstance(seq, bool):
            seq = n
        complete = (
            bool(text)
            and not _unfinished(row, native_daily=native_daily)
            and (native_daily or not isinstance(msg, dict) or not _unfinished(msg))
        )
        if not text:
            issue("incomplete")
        yield (
            n,
            Message(
                thread,
                str(ref),
                role,
                text,
                when,
                seq,
                str(request),
                complete,
                fallback_at=0 if when else fallback,
                anonymous=anonymous,
                legacy_first=digest(None, role, text, 0) if anonymous and basis == 0 else "",
                segment=bisect_right(cuts, n),
                approval=not native_daily and approval_event(row, msg, row.get("content")),
                assessment=not native_daily and assessment_event(row, msg, row.get("content")),
            ),
        )


def extract_messages(rows, namespace, origin, fallback, issue, *, native_daily=False, cuts=()):
    if not isinstance(rows, list):
        raise ReadIssue("incompatible")
    if native_daily and len(rows) > EXPORT_PAGE_ROWS:
        issue("incomplete")
        rows = rows[-EXPORT_PAGE_ROWS:]
    # Non-streaming callers may hold one normalized page. Tool events
    # never consume that space. The scheduler uses _export_pages for more.
    result = []
    for start in range(0, len(rows), EXPORT_PAGE_ROWS):
        block = enumerate(rows[start : start + EXPORT_PAGE_ROWS], start)
        for _, m in _events(block, namespace, fallback, issue, native_daily, cuts=cuts):
            if len(result) >= EXPORT_PAGE_ROWS:
                raise ReadIssue("scan_limit")
            result.append(m)
    if rows and not result:
        issue("incompatible")
    return result


@dataclass
class ResearchPages:
    pages: Iterable[list[Message]]
    # Old anonymous prompt IDs counted from the start of the former tail.
    basis: int = 0
    folders: tuple[str, ...] = ()


def _export_pages(rows, namespace, fallback, issue, active, basis, cuts=()):
    # The parsed document is already bounded by MAX_CACHE. Index only row
    # positions, never a second full copy of the normalized conversations.
    turns = defaultdict(list)
    replies = defaultdict(list)
    total = 0
    for start in range(0, len(rows), EXPORT_PAGE_ROWS):
        active()
        block = enumerate(rows[start : start + EXPORT_PAGE_ROWS], start)
        for i, m in _events(block, namespace, fallback, issue, False, basis, cuts):
            total += 1
            if total > EXPORT_INDEX_LIMIT:
                raise ReadIssue("scan_limit")
            if m.role == "assistant" and m.request:
                replies[m.thread, m.request].append(i)
            else:
                turns[m.thread].append((m.seq, m.at, m.role != "user", i, m.request, m.message_ref))
    if rows and not total:
        issue("incompatible")

    def events(indices):
        numbered = ((i, rows[i]) for i in indices)
        return _events(numbered, namespace, fallback, lambda _: None, False, basis, cuts)

    def split_conflict(indices):
        # Compare a sparse group without materializing its intervening turns
        # or retaining answer bodies for every source clock.
        prompt = answer = None
        clocks = {}
        for n, (i, m) in enumerate(events(indices)):
            if n % EXPORT_PAGE_ROWS == 0:
                active()
            if m.role == "user":
                if prompt and (m.text, m.complete) != (prompt.text, prompt.complete):
                    return True
                prompt = m
            elif usable_answer(m, cursor=True)[0]:
                if answer and m.text != answer.text and (not m.at or 0 in clocks):
                    return True
                if m.at in clocks:
                    _, previous = next(events([clocks[m.at]]))
                    if previous.text != m.text:
                        return True
                clocks[m.at] = i
                answer = m
        return False

    copies = defaultdict(list)
    conflicts = set()

    def materialize(indices):
        active()
        positions = set(indices)
        page = []
        for _, m in events(indices):
            if m.message_ref:
                key = m.thread, m.ref
                group = copies.pop(key, ())
                if group and not positions.issuperset(group) and split_conflict(group):
                    conflicts.add(key)
                if key in conflicts:
                    # Preserve the boundary even though no member can own a
                    # reply. Do not make a whole sparse interval one page.
                    m = replace(m, split_conflict=True)
            page.append(m)
        return page

    page = []
    for thread, ordered in turns.items():
        ordered.sort()
        last = {request: n for n, (*_, request, _) in enumerate(ordered) if request}
        counts = Counter(ref for *_, ref in ordered if ref)
        target = None
        for _, _, assistant, i, _, ref in ordered:
            if not assistant:
                target = (thread, ref) if ref and counts[ref] > 1 else None
            if target:
                copies[target].append(i)
        # Keep all users sharing one request in the same group. A duplicate
        # request must remain ambiguous, even at a page boundary.
        group = []
        through = -1
        for n, (_, _, assistant, i, request, _) in enumerate(ordered):
            if not assistant and n > through and group:
                if len(page) + len(group) > EXPORT_PAGE_ROWS:
                    yield materialize(page)
                    page = []
                page.extend(group)
                group = []
            group.append(i)
            if request:
                through = max(through, last[request])
                group.extend(replies.pop((thread, request), ()))
            if len(group) > EXPORT_PAGE_ROWS:
                # Never assert a partial set of candidates is a unique answer.
                raise ReadIssue("scan_limit")
        if len(page) + len(group) > EXPORT_PAGE_ROWS:
            yield materialize(page)
            page = []
        page.extend(group)
    if page:
        yield materialize(page)


def parse_export(
    data,
    path,
    origin,
    namespace,
    stamp,
    issue,
    *,
    native_daily=False,
    research_active=None,
    basis=0,
    with_inventory=False,
):
    try:
        text = text_bytes(data)
        # Compact positions, not copies of the text or whole messages.
        cuts = array("I")
        folders = ()
        if path.suffix.lower() == ".jsonl":
            rows = []
            gap = False
            # Only physical newlines delimit JSON records. Unicode paragraph
            # separators can be literal characters inside a quoted answer.
            for line in io.StringIO(text, newline=None):
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    issue("invalid_text")
                    # Retain the old row numbering for anonymous identities.
                    # The missing line may have been a different question.
                    gap = True
                    continue
                if gap and isinstance(row, dict):
                    cuts.append(len(rows))
                gap = not isinstance(row, dict)
                rows.append(row)
        else:
            doc = json.loads(text)
            if isinstance(doc, dict):
                if with_inventory and research_active and not native_daily:
                    folders = project_folders(doc.get("project_inventory"))
                data = doc.get("value", doc)
                rows = data.get("entries", data.get("messages")) if isinstance(data, dict) else None
            else:
                rows = doc
            if isinstance(rows, list) and not native_daily:
                cuts.extend(i for i, row in enumerate(rows) if not isinstance(row, dict))
        if research_active and isinstance(rows, list) and (len(rows) > EXPORT_PAGE_ROWS or basis):
            if basis is None:
                basis = max(0, len(rows) - EXPORT_PAGE_ROWS)
            return ResearchPages(
                _export_pages(rows, namespace, stamp, issue, research_active, basis, cuts),
                basis,
                folders,
            )
        messages = extract_messages(
            rows, namespace, origin, stamp, issue, native_daily=native_daily, cuts=cuts
        )
        return ResearchPages((messages,), folders=folders) if folders else messages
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
            basis = checkpoint.get("qa_basis", {}).get(key, 0)
            if isinstance(basis, str):
                basis = None if basis == sig else -1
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
                    research_active=None if require_message_time else active,
                    basis=basis,
                    with_inventory=kind in ("orca_export", "grok_export"),
                ),
            )
        except ReadIssue as exc:
            issue(exc.code)
        except OSError:
            issue("unreadable")
