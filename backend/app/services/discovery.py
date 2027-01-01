"""An install snapshot is never a grant. Only a confirmed choice can enqueue a reader."""

import re
from dataclasses import dataclass

from sqlalchemy import select

from app.core.errors import AppError
from app.models.app_profiles import AppProfile
from app.models.insights import Article
from app.models.library import AppDiscovery, Entry, Project, Source, now_ms
from app.models.project_index import ProjectRoot
from app.repositories.audit import log
from app.repositories.owned import writing
from app.schemas.collection import Plan
from app.schemas.library import Candidate, ConnectionResult, DiscoveryView
from app.services import sources
from app.tools import app_icons, daily, installed
from app.tools.documents import ReadIssue, private_text


def selected(row):
    """An old snapshot, a missing list, or a damaged setting never implies consent."""
    values = row.scan_locations
    if (
        not isinstance(values, list)
        or not values
        or any(not isinstance(k, str) or k not in installed.LOCATIONS for k in values)
        or len(set(values)) != len(values)
    ):
        return ()
    return tuple(k for k in installed.LOCATIONS if k in values)


def inventory(scan, locations):
    try:
        apps, partial = scan(locations)
        return apps, partial
    except (OSError, ReadIssue, ValueError, RuntimeError):
        return {}, True


def initialize(state, owner):
    """At most once per process start. A new or upgraded library starts with scanning off."""
    with writing(state.db) as db:
        row = db.get(AppDiscovery, owner)
        if row is None:
            db.add(AppDiscovery(owner_id=owner, apps={}, partial=False, scanned_at=0))
            return
        if not row.scan_enabled or not selected(row):
            return
        version = row.version
    refresh(state, owner, version, startup=True)


def notice(state, owner):
    if state.discoverer is not None:
        with state.db() as db:
            row = db.get(AppDiscovery, owner)
            if row is not None and not row.dismissed:
                # Upgrades can also have a pristine scan record. Never interrupt an
                # existing library or infer first use from an empty news filter.
                empty = not any(
                    db.scalar(select(model.id).filter_by(owner_id=owner).limit(1))
                    for model in (Source, Entry, Project, ProjectRoot, AppProfile, Article)
                )
                prompt = (
                    {"discovery_count": len(row.apps)}
                    if row.scanned_at
                    else {"discovery_prompt": row.version}
                )
                return {**prompt, "first_use": True} if empty else prompt
    return {}


def require(state, db, owner, version=None):
    if state.demonstration or state.discoverer is None:
        raise AppError("discovery_disabled", "只能在本机个人库发现应用。", 403)
    row = db.get(AppDiscovery, owner)
    if row is None:
        raise AppError("not_found", "没有本人的发现记录。", 404)
    if version is not None and version != row.version:
        raise AppError("stale_version", "应用列表已变动。请重新查看后选择。", 409)
    return row


def title_of(item):
    return item if isinstance(item, str) else item["title"]


def view(row):
    entries = []
    for key, item in row.apps.items():
        spec = installed.DIRECT.get(key)
        entries.append(
            Candidate(
                key=key,
                title=title_of(item),
                icon=app_icons.validated(item.get("icon")) if isinstance(item, dict) else None,
                native=spec.native if spec else None,
                scope=spec.scope if spec else installed.EXPORT,
            )
        )
    return DiscoveryView(
        version=row.version,
        scan_enabled=row.scan_enabled and bool(selected(row)),
        scan_locations=list(selected(row)),
        scanned_at=row.scanned_at,
        partial=row.partial,
        dismissed=row.dismissed,
        apps=entries,
    )


def report(state, owner):
    with state.db() as db:
        return view(require(state, db, owner))


def require_scanner(state):
    if state.demonstration or state.discoverer is None:
        raise AppError("discovery_disabled", "只能在本机个人库发现应用。", 403)


def save_locations(state, owner, data):
    """Save preselected groups while discovery is off. Never start or authorize a scan."""
    require_scanner(state)
    locations = tuple(k for k in installed.LOCATIONS if k in data.locations)
    with state.discovery_lock, writing(state.db) as db:
        row = require(state, db, owner, data.version)
        previous = selected(row)
        if row.scan_enabled and previous:
            raise AppError("scan_enabled", "扫描已开启。请确认并按新范围重新扫描。", 409)
        if previous == locations:
            return view(row)
        # A corrupt old selection may have left the raw switch on. Repairing it must
        # not turn an ineffective grant into permission to scan on the next startup.
        row.scan_enabled = False
        row.scan_locations = list(locations)
        # The cached inventory belongs to the old scope and cannot authorize new choices.
        row.apps, row.scanned_at, row.partial = {}, 0, False
        row.version += 1
        log(db, owner, "discovery", "locations_saved")
        return view(row)


def configure(state, owner, data):
    """Only a user's switch or a saved change of scope can grant a continuing scan."""
    require_scanner(state)
    locations = tuple(k for k in installed.LOCATIONS if k in data.locations)
    with state.discovery_lock:
        with state.db() as db:
            row = require(state, db, owner, data.version)
            if not data.enabled and locations != selected(row):
                raise AppError("invalid_choice", "关闭扫描时请保留原范围。", 422)
            if row.scan_enabled == data.enabled and selected(row) == locations:
                return view(row)
        if data.enabled:
            result = inventory(state.discoverer, locations)
        with writing(state.db) as db:
            row = require(state, db, owner, data.version)
            if data.enabled:
                set_snapshot(row, result, same_scope=locations == selected(row))
            else:
                row.dismissed = True
            row.scan_locations = list(locations)
            row.scan_enabled = data.enabled
            row.version += 1
            log(db, owner, "discovery", "scan_enabled" if data.enabled else "scan_disabled")
            return view(row)


def set_snapshot(row, result, *, same_scope):
    apps, partial = result
    # A failed scan can reuse a previous inventory only for the same installation groups.
    if not (same_scope and partial and not apps and row.apps):
        row.apps, row.scanned_at = apps, now_ms()
    row.partial = partial


def refresh(state, owner, version, *, startup=False):
    require_scanner(state)
    # A refresh has no scope argument. Only the persisted allow-list can determine where to look.
    with state.discovery_lock:
        with state.db() as db:
            row = require(state, db, owner, version)
            locations = selected(row)
            if not row.scan_enabled or not locations:
                raise AppError("scan_consent_required", "请先选择位置并打开扫描开关。", 409)
        result = inventory(state.discoverer, locations)
        with writing(state.db) as db:
            row = require(state, db, owner, version)
            if not startup and result[1] and not result[0] and row.apps:
                raise AppError(
                    "scan_unavailable", "安装目录暂不可用。已保留上次结果，请稍后重试。", 503
                )
            set_snapshot(row, result, same_scope=True)
            row.version += 1
            log(db, owner, "discovery", "startup" if startup else "rescan")
            return view(row)


def dismiss(state, owner, version):
    if state.demonstration or state.discoverer is None:
        raise AppError("discovery_disabled", "只能在本机个人库发现应用。", 403)
    with state.discovery_lock, writing(state.db) as db:
        row = require(state, db, owner, version)
        if not row.dismissed and not row.scanned_at:
            row.version += 1
            log(db, owner, "discovery", "skipped")
        row.dismissed = True
        return view(row)


@dataclass(frozen=True)
class Scope:
    kind: str
    location: str
    automatic: bool
    schedule: Plan | None = None
    project_id: str | None = None


def target(row, choice, automatic):
    if choice.schedule is not None:
        automatic = choice.schedule.mode != "manual"
    if choice.app == "other":
        if (
            not choice.name.strip()
            or choice.name != choice.name.strip()
            or not re.fullmatch(r"[\w ·+.()（）-]{1,36}", choice.name)
            or private_text(choice.name)
            or choice.mode == "native"
        ):
            raise AppError("invalid_choice", "填写应用名，并指定一个文件或专用文件夹。", 422)
        title = choice.name
    elif choice.app not in row.apps:
        raise AppError("invalid_choice", "该应用不在本次发现列表中。请重新扫描。", 422)
    else:
        title = title_of(row.apps[choice.app])
    if choice.mode == "native":
        spec = installed.DIRECT.get(choice.app)
        if not spec or not spec.native:
            raise AppError("invalid_choice", "此应用需手动选择导出位置。", 422)
        kind = spec.native
        if kind in daily.KINDS and not automatic and choice.schedule is None:
            raise AppError("invalid_choice", "日报需单独确认每天检查。", 422)
        label = sources.TITLES.get(kind, title + " · 本机问答")
    else:
        kind = choice.mode
        label = title + (" · 导出文件" if kind == "ai_file" else " · 资料夹")
    return Scope(kind, choice.location, automatic, schedule=choice.schedule), label


def connect(state, owner, data):
    """Validate and persist the *entire* selection before dispatching any reading jobs."""
    queued = []
    results = []
    with writing(state.db) as db:
        row = require(state, db, owner, data.version)
        if (
            data.run_once
            and any(c.app != "other" for c in data.choices)
            and not (row.scan_enabled and row.scanned_at and selected(row))
        ):
            raise AppError("scan_consent_required", "请先重新核对查找范围。", 409)
        scopes = [(c, *target(row, c, data.automatic)) for c in data.choices]
        now = state.scheduler.clock()
        for choice, scope, label in scopes:
            item = sources.create(db, owner, scope, app_key=choice.app, label=label, now=now)
            if scope.schedule is not None and not data.run_once:
                # Never interpret choosing a time (or choosing manual) as "run now".
                results.append(item)
                continue
            job = state.scheduler.prepare(
                db,
                owner,
                item.id,
                item.version,
                automatic=not data.run_once and scope.kind in daily.KINDS,
                window=data.window,
                as_of=now,
                first=True,
            )
            if data.run_once and job is None:
                # Never retain a partial grant when a requested run wasn't reserved.
                raise AppError("busy", "未能安排本次收录，请稍后重试。", 503)
            if job:
                queued.append((job, item.kind))
                item.recent = job
                item.last_attempt = job.created_at
            results.append(item)
        row.version += 1
        row.dismissed = True
        version = row.version
    for job, kind in queued:
        state.scheduler.dispatch(owner, job, kind)
    return ConnectionResult(sources=results, version=version)
