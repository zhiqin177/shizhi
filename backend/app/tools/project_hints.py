"""Read metadata from ONE authorized application, never follow a path found there."""

import io
import json
import os
import sqlite3
import stat
import time
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

import zstandard

from app.core.errors import AppError
from app.services.research import digest, timestamp
from app.tools import histories, orca_catalog, project_folder
from app.tools.conversations import no_links
from app.tools.documents import ReadIssue, pinned_directory
from app.tools.project_inventory import display_name

# Match only the existing, versioned local source readers. Other apps can still import
# their authorized material, but never cause a guess from titles, prompts or filenames.
HISTORIES = frozenset(
    {"codex_history", "claude_history", "workbuddy_history", "deepseek_history", "gemini_history"}
)
SUPPORTED = HISTORIES | {"orca", "qwen_history"}
PREFIX_LIMIT = 128 * 1024
TOTAL_BYTES = 24 * 1024 * 1024
MAX_FILES = 3000
MAX_HEADERS = 32
SCAN_SECONDS = 3.0


@dataclass(frozen=True, repr=False)
class Hint:
    name: str
    location: str | None
    reference: str
    latest_at: int | None


def _declared(instance, now, active):
    # Do not call capture(): agent status, current worktree and generic activity
    # are intentionally out of scope. No command or argument comes from a request.
    start = time.monotonic()
    data = []
    for key in ("projects", "repos", "spaces"):
        active()
        remaining = SCAN_SECONDS - (time.monotonic() - start)
        if remaining <= 0:
            raise orca_catalog.Unavailable()
        data.append(orca_catalog.read_fields(key, timeout=remaining))
    active()
    catalog = orca_catalog.build_snapshot(*data, None, None, "", now=now)
    groups = {g.id: g for g in catalog.groups if not g.hidden}
    # The selector has already restricted the data to this Mac. Only the CLI's
    # exact "<repo id>::<absolute path>" form can resolve a registered project.
    # A display name, a remote id, or a folder title cannot supply a path.
    by_instance = {digest("oc-area-local", row["instanceId"]): row for row in data[2]["records"]}
    if len(by_instance) != len(data[2]["records"]):
        raise orca_catalog.Unavailable("mismatch")
    visible = {}
    for area in catalog.areas:
        if area.hidden or area.archived or area.independent or area.group not in groups:
            continue
        visible.setdefault(area.group, []).append(area)
    result = []
    for group_id, areas in visible.items():
        name = display_name(groups[group_id].name)
        if not name or name == "未命名项目" or not project_folder.valid_project_name(name):
            continue
        latest = max((area.last or 0 for area in areas), default=0) or None
        main = {by_instance[a.id]["repoId"] for a in areas if a.main}
        locations = {}
        for area in areas:
            row = by_instance[area.id]
            repo = row["repoId"]
            prefix = repo + "::"
            if (repo in main and not area.main) or not row["id"].startswith(prefix + "/"):
                continue
            item = _path_hint(row["id"][len(prefix) :], area.last, instance, now)
            if item:
                locations[item.location] = item
        if not locations:
            result.append(Hint(name, None, group_id, latest))
        for item in locations.values():
            stamp = latest if len(locations) == 1 else item.latest_at
            result.append(Hint(name, item.location, item.reference, stamp))
    return result, False


def _directory(obj, kind):
    if not isinstance(obj, dict):
        return None
    category = obj.get("type")
    if kind == "codex_history":
        if category != "session_meta" or not isinstance(obj.get("payload"), dict):
            return None
        fields = obj["payload"]
        source = fields.get("source")
        if isinstance(source, dict) and "subagent" in source:
            return None
        if source == "subagent" or fields.get("parent_thread_id"):
            return None
        return fields.get("cwd")
    if obj.get("isSidechain") or obj.get("isMeta") or obj.get("parentSessionId"):
        return None
    if kind == "gemini_history":
        # No attempt to invert a project hash or look up unrelated preferences.
        return obj.get("cwd") if isinstance(obj.get("messages"), list) else None
    if kind == "deepseek_history":
        return obj.get("cwd") if category == "session" else None
    if kind == "workbuddy_history" and category == "message":
        return obj.get("cwd") if obj.get("role") in ("user", "assistant") else None
    return obj.get("cwd") if category in ("user", "assistant", "session_meta") else None


def _metadata(stream, kind, limit, size):
    if kind == "deepseek_history":
        # Read just the bounded first record, including a decompression ceiling.
        try:
            with zstandard.ZstdDecompressor(max_window_size=8 * 1024 * 1024).stream_reader(
                io.BytesIO(stream.read(limit))
            ) as prefix:
                line = prefix.read(limit + 1).split(b"\n", 1)[0]
        except zstandard.ZstdError:
            raise ReadIssue("history_format") from None
        if len(line) > limit:
            return None, limit, True
        lines = io.BytesIO(line)
    elif kind == "gemini_history":
        if size > limit:
            return None, limit, True
        obj = json.loads(stream.read(limit))
        return _directory(obj, kind), size, False
    else:
        lines = stream
    used = 0
    for _ in range(1 if kind in ("codex_history", "deepseek_history") else MAX_HEADERS):
        line = lines.readline(limit - used + 1)
        used += len(line)
        if used > limit:
            return None, limit, True
        if not line:
            break
        location = _directory(json.loads(line), kind)
        if location is not None:
            return location, used, False
    return None, used, (kind not in ("codex_history", "deepseek_history") and size > used)


def _info(item):
    fd = pinned_directory(item.parent)
    try:
        info = os.stat(item.name, dir_fd=fd, follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid():
            raise ReadIssue("unsafe_file")
        return info
    finally:
        os.close(fd)


def _version(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _prefix(item, kind, budget, expected):
    """Only recognize explicit, top-level workspace fields, not paths mentioned in text."""
    fd = pinned_directory(item.parent)
    try:
        handle = os.open(item.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    finally:
        os.close(fd)
    with os.fdopen(handle, "rb") as stream:
        info = os.fstat(handle)
        if _version(info) != expected or info.st_nlink != 1:
            raise ReadIssue("changed")
        limit = min(PREFIX_LIMIT, budget)
        try:
            location, used, issue = _metadata(stream, kind, limit, info.st_size)
        except (ValueError, RecursionError, ReadIssue):
            return None, None, limit, True
        if kind == "deepseek_history":
            used = limit
        if _version(os.fstat(handle)) != expected or _version(_info(item)) != expected:
            return None, None, used, True
        return location, info.st_mtime_ns // 1_000_000, used, issue


def _path_hint(path, stamp, data, now):
    if not isinstance(path, str) or not path.isprintable() or ".." in path.split("/"):
        return None
    try:
        path.encode("utf-8")
        safe = project_folder.project_hint_path(path, data)
    except (AppError, UnicodeError):
        return None
    if safe is None or not (name := display_name(safe.name)):
        return None
    return Hint(name, str(safe), str(safe), stamp if stamp and 0 < stamp <= now else None)


def _qwen(data, now, active):
    """Only an explicit workdir in the non-deleted chat index, never message bodies or settings."""
    path = histories.location("qwen_history")
    no_links(path)
    before = _version(_info(path))
    limited = False
    wal = path.with_name(path.name + "-wal")
    if wal.is_symlink() or (wal.exists() and _info(wal).st_size > 32):
        raise ReadIssue("index_busy")
    deadline = time.monotonic() + SCAN_SECONDS
    result = []
    try:
        with closing(
            sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True, timeout=1)
        ) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 1_000_000)
            db.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
            if not db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='chats'"
            ).fetchone():
                raise ReadIssue("history_format")
            cols = {x[1] for x in db.execute("PRAGMA table_info(chats)")}
            if not {"deleted_at", "id", "cwd"}.issubset(cols):
                raise NoProjectMetadata()
            stamp = "updated_at" if "updated_at" in cols else "NULL"
            active()
            rows = db.execute(
                f"SELECT cwd,{stamp} FROM chats WHERE deleted_at IS NULL AND typeof(cwd)='text' AND length(cwd)<=4096 ORDER BY 2 DESC,1 LIMIT ?",
                (MAX_FILES + 1,),
            )
            for i, (location, value) in enumerate(rows):
                if i >= MAX_FILES:
                    limited = True
                    break
                if i % 32 == 0:
                    active()
                if item := _path_hint(location, timestamp(value), data, now):
                    result.append(item)
    except sqlite3.Error:
        raise ReadIssue("history_format") from None
    if (
        _version(_info(path)) != before
        or wal.is_symlink()
        or (wal.exists() and _info(wal).st_size > 32)
    ):
        raise ReadIssue("changed")
    return result, limited


class NoProjectMetadata(Exception):
    """This version of an otherwise supported application has no usable project index."""


def _history(kind, data, now, active):
    # Enumerate only the shape used for this approved app. None of the working
    # directories declared by these headers is touched, even with stat().
    root = histories.location(kind)
    start = time.monotonic()
    remaining = TOTAL_BYTES
    partial = False
    result = []

    def report(_issue):
        nonlocal partial
        partial = True

    def check():
        active()
        if time.monotonic() - start > SCAN_SECONDS:
            raise TimeoutError

    try:
        entries = histories.enumerate_files(root, histories.SHAPES[kind], check, report)
        candidates = []
        for item in entries:
            try:
                info = _info(item)
                candidates.append((info.st_mtime_ns, item, _version(info)))
            except (OSError, ReadIssue):
                partial = True
        partial |= len(candidates) > MAX_FILES
        for _, item, expected in sorted(candidates, reverse=True)[:MAX_FILES]:
            check()
            if remaining <= 0:
                partial = True
                break
            try:
                path, stamp, size, issue = _prefix(item, kind, remaining, expected)
            except (ReadIssue, OSError):
                partial = True
                continue
            remaining -= size
            partial |= issue
            if hint := _path_hint(path, stamp, data, now):
                result.append(hint)
    except TimeoutError:
        partial = True
    return result, partial


def read(kind: str, data: Path, now: int, active) -> tuple[list[Hint], bool]:
    if kind not in SUPPORTED:
        raise ReadIssue("unavailable")
    active()
    if kind == "orca":
        return _declared(data, now, active)
    if kind == "qwen_history":
        return _qwen(data, now, active)
    return _history(kind, data, now, active)
