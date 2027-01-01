"""Explicit source grants. Listing a grant does not open the source."""

import subprocess
from pathlib import Path

from sqlalchemy import func, literal_column, select

from app.core.errors import AppError
from app.models.app_profiles import AppProfile
from app.models.library import Entry, Origin, Project, Source, SyncRun, now_ms
from app.repositories.audit import log
from app.repositories.owned import all_for, owned
from app.schemas.collection import Manual, parse_plan
from app.schemas.library import Collected, Counts, PickResult, RunView, SourceView
from app.services.collection import initial
from app.services.research import digest, normalized
from app.tools import daily, installed
from app.tools.documents import MESSAGES, authorized_location

PROFILE_PREFIX = "profile:"
TITLES = {
    "grok_daily": "Grok Bot 每日资讯 · 本机缓存",
    "grok_file": "每日资讯 · 指定文件",
    "grok_folder": "每日资讯 · 专用文件夹",
    "orca": "Orca 本机历史",
    "grok": "Grok Bot 本机缓存",
    "orca_export": "Orca 导出",
    "grok_export": "Grok Bot 导出",
    "reports": "报告收件箱",
    "progress_file": "指定进度文件",
    "progress_drop": "进度投递目录",
}
ACTIVE = ("running", "queued")
APP_HISTORY = frozenset(
    d.native for d in installed.DIRECT.values() if d.native and d.native.endswith("_history")
)
AI_FILES = ("ai_file", "ai_folder")
NATIVE = ("orca", "grok", "grok_daily", *APP_HISTORY)
FOLDERS = ("reports", "progress_drop", "grok_folder", "ai_folder")
APP_KEYS = {d.native: key for key, d in installed.DIRECT.items()}


def legacy_app_name(label):
    # Only the final suffix describes the grant. The application itself may contain a middle dot.
    return normalized(label.rsplit(" · ", 1)[0])


def pick(kind):
    # The command consists entirely of literals. No path or text is interpolated into AppleScript.
    script = (
        'POSIX path of (choose folder with prompt "请选择拾知专用的文件夹")'
        if kind in FOLDERS
        else 'POSIX path of (choose file with prompt "请选择要交给拾知的一个文件")'
    )
    try:
        item = subprocess.run(
            ["/usr/bin/osascript", "-e", script],
            cwd="/",
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=120,
            check=True,
        )
        path = item.stdout.decode("utf-8").rstrip("\n")
    except (OSError, UnicodeError, subprocess.SubprocessError):
        raise AppError("no_selection", "没有选定位置。也可以手动填入路径。", 422) from None
    return PickResult(location=str(authorized_location(path, kind)))


def run_view(row):
    return RunView(
        window=row.intake_window,
        id=row.id,
        source_id=row.source_id,
        state=row.state,
        created_at=row.created_at,
        started_at=row.started_at,
        finished_at=row.finished_at,
        stats=Counts.model_validate(row.stats),
        reason=row.reason,
        message=MESSAGES.get(row.reason, ""),
    )


def collected(db, row):
    """Lifetime counts come only from retained entries, not the latest incremental run."""
    if row.kind not in ("orca", "grok_daily", *APP_HISTORY, *AI_FILES):
        return None
    total, answered = db.execute(
        select(
            func.count(Entry.id.distinct()),
            func.count(Entry.id.distinct()).filter(
                Entry.category == "question", Entry.missing == "", Entry.body != ""
            ),
        )
        .select_from(Origin)
        .join(Entry, Entry.id == Origin.entry_id)
        .where(
            Origin.source_id == row.id,
            Origin.kind.in_(
                ("ai", "reports") if row.kind in AI_FILES else (row.kind.removesuffix("_history"),)
            ),
            Origin.owner_id == row.owner_id,
            Entry.owner_id == row.owner_id,
        )
    ).one()
    return Collected(total=total, answered=answered)


def display_label(row):
    # Old default labels are presentation metadata, never publisher evidence.
    if row.kind in ("grok_file", "grok_folder") and row.label == "Grok Bot " + TITLES[row.kind]:
        return TITLES[row.kind]
    return row.label


def view(db, row):
    last = db.scalar(
        select(SyncRun)
        .where(SyncRun.owner_id == row.owner_id, SyncRun.source_id == row.id)
        .order_by(SyncRun.created_at.desc(), literal_column("rowid").desc())
        .limit(1)
    )
    access = None
    schedule = row.collection_schedule
    if (row.app_key or "").startswith(PROFILE_PREFIX):
        # A paused profile retains its grant and may have a new plan that has
        # never run. A detached source must not inherit a replacement grant.
        schedule = db.scalar(
            select(AppProfile.schedule).filter_by(
                owner_id=row.owner_id, source_id=row.id, id=row.app_key.removeprefix(PROFILE_PREFIX)
            )
        )
        access = "granted" if schedule is not None else "revoked"
    return SourceView(
        id=row.id,
        kind=row.kind,
        managed_by_profile=access is not None,
        profile_access=access,
        # Internal profile links are not installation keys accepted by older clients.
        app_key=None if access else row.app_key or APP_KEYS.get(row.kind),
        label=display_label(row),
        location=row.location,
        project_id=row.project_id,
        version=row.version,
        enabled=row.enabled,
        automatic=row.automatic,
        schedule=schedule,
        next_collection_at=row.next_collection_at if row.enabled and row.automatic else None,
        last_attempt=row.last_attempt,
        last_success=row.last_success,
        recent=run_view(last) if last else None,
        collected=collected(db, row),
    )


def listing(db, owner):
    return [
        view(db, row)
        for row in db.scalars(
            select(Source).where(Source.owner_id == owner).order_by(Source.created_at.desc(), Source.id)
        )
    ]


def check_project(db, owner, project_id):
    if project_id and owned(db, Project, owner, project_id).state != "active":
        raise AppError("not_followed", "请先选择跟进这个项目，再允许读取进度。", 409)


def create(db, owner, data, *, now=None, app_key=None, label=None, enabled=True):
    check_project(db, owner, data.project_id)
    kind = data.kind
    app_key = app_key or APP_KEYS.get(kind)
    label = label or TITLES[kind]
    if app_key and not app_key.startswith(PROFILE_PREFIX):
        # A legacy connection for this same application would block subsequent profile edits.
        match = AppProfile.normalized_name == legacy_app_name(label)
        if app_key != "other":
            match = match | (AppProfile.app == app_key)
        if db.scalar(select(AppProfile.id).where(AppProfile.owner_id == owner, match)):
            raise AppError("already_classified", "这项应用已添加，请在应用设置中选择读取范围。", 409)
    path = None if kind in NATIVE else authorized_location(data.location, kind)
    location = str(path) if path else ""
    identity = digest("native", kind) if not path else digest("path", normalized(location))
    for current in all_for(db, Source, owner):
        if identity == current.identity:
            raise AppError("already_selected", "已添加过这个来源。请在已有卡片中恢复或检查。", 409)
        # Two different grants must not interpret the same file as both a report and progress.
        if path and current.location:
            existing = Path(current.location)
            if (
                current.kind in FOLDERS and normalized(str(path.parent)) == normalized(str(existing))
            ) or (kind in FOLDERS and normalized(str(existing.parent)) == normalized(location)):
                raise AppError(
                    "scope_overlap", "这个文件已在其他授权范围内。请为不同用途选择独立位置。", 409
                )
    stamp = now if now is not None else now_ms()
    plan = data.schedule
    row = Source(
        owner_id=owner,
        created_at=stamp if kind in daily.KINDS or plan else now_ms(),
        kind=kind,
        location=location,
        identity=identity,
        project_id=data.project_id,
        label=label,
        app_key=app_key,
        enabled=enabled,
        automatic=enabled and data.automatic,
        collection_schedule=plan.model_dump() if plan else None,
        next_collection_at=initial(plan, stamp) if enabled and plan else None,
    )
    db.add(row)
    db.flush()
    log(db, owner, "source", "granted", row.id)
    return view(db, row)


def stop_runs(db, row):
    for task in all_for(
        db, SyncRun, row.owner_id, SyncRun.source_id == row.id, SyncRun.state.in_(ACTIVE)
    ):
        task.state = "paused"
        task.intake_cursor = None
        task.finished_at = now_ms()
        task.reason = "paused"


def change(db, owner, key, data, *, now=None, via_profile=False):
    row = owned(db, Source, owner, key, data.version)
    if (row.app_key or "").startswith(PROFILE_PREFIX) and not via_profile:
        # Old settings can revoke a grant but can never reactivate a detached scope.
        if data.enabled or data.schedule is not None:
            raise AppError("profile_required", "请在对应的应用设置中单独授权并开启收件。", 409)
        profile = db.scalar(select(AppProfile).filter_by(owner_id=owner, source_id=key))
        if profile:
            profile.source_id = None
            profile.touch()
            row.touch()
            log(db, owner, "app_profile", "read_revoke", profile.id)
    if data.enabled:
        check_project(db, owner, row.project_id)
        if row.kind not in NATIVE:
            authorized_location(row.location, row.kind)
    plan = data.schedule
    if plan is None and row.collection_schedule is not None:
        # Older clients can pause a custom plan without discarding its timing.
        previous = parse_plan(row.collection_schedule)
        if not data.enabled or (data.automatic and previous.mode != "manual"):
            plan = previous
        elif not data.automatic:
            plan = Manual(mode="manual")
        else:
            raise AppError("schedule_required", "请先选择具体的自动收集频率。", 409)
    definition = plan.model_dump() if plan else None
    if (row.enabled, row.automatic, row.collection_schedule) != (
        data.enabled,
        data.automatic,
        definition,
    ):
        stop_runs(db, row)
        stamp = now if now is not None else now_ms()
        if row.kind in daily.KINDS and data.enabled and not row.enabled:
            # A renewed grant must not backfill the days the user had switched off.
            row.checkpoint = {
                **row.checkpoint,
                "daily_since": daily.day(stamp),
                "daily_progress": {},
            }
            row.last_attempt = None
        row.enabled, row.automatic = data.enabled, data.automatic
        row.collection_schedule = definition
        row.next_collection_at = initial(plan, stamp) if plan and row.automatic else None
        row.touch()
        log(db, owner, "source", "enabled" if row.enabled else "paused", key)
        db.flush()
    return view(db, row)
