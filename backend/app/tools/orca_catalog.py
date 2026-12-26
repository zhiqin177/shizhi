"""One user-initiated local snapshot. Filter at the CLI boundary before Python sees the rows."""

import json
import os
import subprocess
import time
from collections import defaultdict
from pathlib import Path

from pydantic import ValidationError

from app.models.library import now_ms
from app.schemas.portfolio import Area, Group, PortfolioSnapshot
from app.services.research import digest, normalized
from app.tools.documents import ReadIssue
from app.tools.workspace import LOCAL_CLI, safe_line

JQ = Path("/usr/bin/jq")
LIMIT = 10000
# Fixed local reads only. stdout of Orca connects directly to the selector's stdin.
# For the status feed retain only identities, state, timestamps and standalone folder names.
# Ignore non-local hosts. Never invoke 'agent read', 'worktree ps', 'terminal' or search.
QUERIES = {
    "projects": (("project", "list"), ".result.projects|map({id,displayName,sourceRepoIds,kind})"),
    "repos": (
        ("repo", "list"),
        '.result.repos|map(select((.executionHostId // "local")=="local")|{id,hidden:(.hiddenAt!=null)})',
    ),
    "spaces": (
        ("worktree", "list", "--limit", "10000"),
        ".result | {truncated,totalCount,remote:((.hostScope.omittedHostIds // [])|length>0),"
        'records:(.worktrees|map(select(.hostId=="local")|{id,repoId,projectId,instanceId,'
        "displayName,isArchived,isMainWorktree,lastActivityAt,workspaceStatus})),"
        "returned:(.worktrees|length)}",
    ),
    "current": (
        ("worktree", "current"),
        '.result.worktree | select(.hostId=="local") | {id,instanceId,displayName}',
    ),
    "status": (
        ("agent", "list"),
        '.result|{truncated,records:(.agents|map(select(.hostId=="local" and (.worktreeId|type)=="string")'
        '|{worktreeId,state,updatedAt,folder:(if (.worktreeId|startswith("folder:")) then .workspace else null end)}))}',
    ),
}


class Unavailable(Exception):
    def __init__(self, reason="offline"):
        self.reason = reason
        super().__init__(reason)


def read_fields(resource, *, cwd=Path("/"), timeout=3):
    args, columns = QUERIES[resource]
    if not LOCAL_CLI.is_file() or not JQ.is_file() or timeout <= 0:
        raise Unavailable()
    env = {k: os.environ[k] for k in ("HOME", "USER", "LANG", "TMPDIR") if k in os.environ}
    env["PATH"] = "/usr/bin:/bin"
    try:
        with subprocess.Popen(
            [str(LOCAL_CLI), *args, "--environment", "local", "--json"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=env,
            cwd=cwd,
        ) as child:
            try:
                data = subprocess.run(
                    [str(JQ), "-c", "-e", columns],
                    stdin=child.stdout,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    env=env,
                    cwd="/",
                    timeout=timeout,
                )
                if child.wait(timeout=0.5) or data.returncode:
                    raise Unavailable()
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait()
        if len(data.stdout) > 8 * 1024 * 1024:
            raise Unavailable("incomplete")
        return json.loads(data.stdout)
    except (ValueError, subprocess.SubprocessError, OSError):
        raise Unavailable() from None


def name(value, fallback):
    if not isinstance(value, str) or not value.strip():
        return fallback
    raw = value.strip()
    if len(raw) > 120 or raw.startswith(("/", "~")) or "://" in raw:
        return fallback
    try:
        return safe_line(raw)
    except ReadIssue:
        return fallback


def identity(row, key="id"):
    val = row[key]
    if not isinstance(val, str) or not val.strip() or len(val) > 8192:
        raise Unavailable("mismatch")
    return val


def stamp(value, now):
    return value if type(value) is int and 0 < value <= now + 300000 else 0


def state(rows):
    states = {v["state"] for v in rows}
    if "working" in states:
        return "working"
    if states & {"waiting", "blocked"}:
        return "waiting"
    if states == {"done"}:
        return "idle"
    return "unknown"


def build_snapshot(projects, repos, spaces, activity, current, expected, *, now=None):
    now = now or now_ms()
    if (
        not isinstance(spaces, dict)
        or spaces.get("truncated") is not False
        or type(spaces.get("returned")) is not int
        or type(spaces.get("totalCount")) is not int
        or spaces.get("returned") != spaces.get("totalCount")
    ):
        raise Unavailable("incomplete")
    if (
        not isinstance(projects, list)
        or not isinstance(repos, list)
        or not isinstance(spaces.get("records"), list)
    ):
        raise Unavailable("mismatch")
    # The selector drops non-local workspaces after counting the response.
    if not len(spaces["records"]) <= spaces["returned"] <= LIMIT:
        raise Unavailable("incomplete")
    if max(len(projects), len(repos)) > LIMIT:
        raise Unavailable("incomplete")
    hidden = {identity(r): r.get("hidden") for r in repos}
    if len(hidden) != len(repos) or not all(isinstance(h, bool) for h in hidden.values()):
        raise Unavailable("mismatch")
    groups = {}
    folders = set()
    links = {}
    locals_seen = {identity(row, "projectId") for row in spaces["records"] if row.get("projectId")}
    for row in projects:
        uid = identity(row)
        if uid in groups:
            raise Unavailable("mismatch")
        sources = set(row.get("sourceRepoIds") or []) & hidden.keys()
        if not sources and uid not in locals_seen:
            continue
        group = Group(
            id=digest("oc-project-local", uid),
            name=name(row.get("displayName"), "未命名项目"),
            hidden=bool(sources) and all(hidden[k] for k in sources),
        )
        groups[uid] = group
        if row.get("kind") == "folder":
            folders.add(uid)
        for k in sources:
            if k in links and links[k] != uid:
                raise Unavailable("mismatch")
            links[k] = uid

    # Agent listings can be shorter than the workspace inventory. Missing evidence means unknown.
    complete = False
    mailbox = defaultdict(list)
    if (
        isinstance(activity, dict)
        and isinstance(activity.get("records"), list)
        and len(activity["records"]) <= LIMIT
    ):
        complete = activity.get("truncated") is False
        for a in activity["records"]:
            raw = identity(a, "worktreeId")
            mailbox[raw].append(a)
    output = []
    seen = set()
    for row in spaces["records"]:
        raw = identity(row)
        if raw in seen:
            raise Unavailable("mismatch")
        seen.add(raw)
        repo = row.get("repoId")
        # A project can mix hidden and visible repositories. Its visibility
        # cannot replace a worktree's own repo, even for a known instance.
        # Standalone folder identities come from the separate feed below.
        if repo not in hidden or type(row.get("isArchived")) is not bool:
            raise Unavailable("incomplete")
        # A path can be reused by a different instance. Never mint a second
        # selectable identity from it or treat two missing IDs as a match.
        if not row.get("instanceId"):
            raise Unavailable("incomplete")
        marker = identity(row, "instanceId")
        group_id = row.get("projectId") or links.get(repo)
        if (repo in links and group_id != links[repo]) or (group_id and group_id not in groups):
            raise Unavailable("mismatch")
        group = groups.get(group_id)
        events = mailbox.pop(raw, [])
        last = max(
            [stamp(row.get("lastActivityAt"), now), *(stamp(a.get("updatedAt"), now) for a in events)]
        )
        is_here = bool(
            current
            and current.get("id") == raw
            and current.get("instanceId") == marker
            and normalized(current.get("displayName") or "") == normalized(expected)
        )
        board = row.get("workspaceStatus")
        output.append(
            Area(
                id=digest("oc-area-local", marker),
                group=group.id if group else None,
                parent=group.name if group else None,
                name=name(row.get("displayName"), "未命名工作区"),
                current=is_here,
                condition=state(events),
                last=last,
                main=row.get("isMainWorktree") is True,
                folder=group_id in folders,
                archived=row.get("isArchived") is True,
                hidden=bool(hidden[repo] or (group and group.hidden)),
                board=board
                if board in ("todo", "completed", "in-review", "in-progress")
                else "unknown",
                independent=group is None,
            )
        )
    if current and current.get("id") and current["id"] not in seen:
        raise Unavailable("incomplete")
    # Folder contexts with no entry in the registered project graph never increase project totals.
    # Their display name cannot establish a link to a registered workspace.
    for token, items in mailbox.items():
        if not token.startswith("folder:") or not token[7:]:
            continue
        newest = max(items, key=lambda e: stamp(e.get("updatedAt"), now))
        output.append(
            Area(
                id=digest("oc-folder-local", token),
                independent=True,
                name=name(newest.get("folder"), "独立文件夹"),
                last=stamp(newest.get("updatedAt"), now),
                condition=state(items),
            )
        )
    return PortfolioSnapshot(
        groups=list(groups.values()),
        areas=sorted(output, key=lambda a: -a.last),
        observed=now,
        activity_complete=complete,
        other_hosts=bool(
            spaces.get("remote")
            or spaces.get("returned") != len(spaces["records"])
            or len(groups) != len(projects)
        ),
    )


def capture(source):
    end = time.monotonic() + 12

    def read(what, required=True):
        try:
            return read_fields(
                what,
                timeout=min(3, end - time.monotonic()),
                cwd=source.root if what == "current" else Path("/"),
            )
        except Unavailable:
            if required:
                raise
            return None

    try:
        return build_snapshot(
            read("projects"),
            read("repos"),
            read("spaces"),
            read("status", False),
            read("current", False),
            source.scope.name,
        )
    except (TypeError, AttributeError, KeyError, ValidationError, ValueError):
        raise Unavailable("mismatch") from None
