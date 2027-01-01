"""Apply the same type's plans inside the caller's single, owner-checked transaction."""

from sqlalchemy import select

from app.core.errors import AppError, conflict
from app.models.app_profiles import AppProfile
from app.models.library import Source, SyncRun
from app.repositories.owned import owned
from app.schemas import source_schedules as spec
from app.schemas.app_profiles import ToolConfirm, ToolPlan
from app.schemas.library import SourceChoice
from app.services import app_profiles, sources
from app.tools import daily


def category(kind: str) -> spec.Category:
    if kind in daily.KINDS:
        return "news"
    if kind == "reports":
        return "reports"
    if kind in ("progress_file", "progress_drop"):
        return "progress"
    if kind in ("orca", "grok", "orca_export", "grok_export", *sources.APP_HISTORY, *sources.AI_FILES):
        return "questions"
    raise conflict()


def save(db, owner, data: spec.ScheduleGroup, now: int) -> spec.SavedGroup:
    # A run may have started since the menu opened. A group change must never
    # implicitly cancel work, start an import or resume a previously paused grant.
    active = db.scalar(
        select(SyncRun.id).where(
            SyncRun.owner_id == owner,
            SyncRun.source_id.in_([item.id for item in data.items]),
            SyncRun.state.in_(sources.ACTIVE),
        )
    )
    if active:
        raise AppError("stale_version", "有来源正在同步，请稍后刷新再设置。", 409)
    receipts = []
    for item in data.items:
        row = owned(db, Source, owner, item.id, item.version)
        if (
            not row.enabled
            or category(row.kind) != data.category
            or not app_profiles.current_grant(db, row)
        ):
            raise conflict()
        plan = item.schedule
        same = row.collection_schedule == plan.model_dump() or (
            row.collection_schedule is None and not row.automatic and plan.mode == "manual"
        )
        proof = item.proof
        profile_version = None
        if (row.app_key or "").startswith(sources.PROFILE_PREFIX):
            key = row.app_key.removeprefix(sources.PROFILE_PREFIX)
            if not proof or proof.profile_id != key or same != (proof.preview_id is None):
                raise conflict()
            if same:
                profile_version = owned(db, AppProfile, owner, key, proof.version).version
            else:
                action = ToolConfirm(
                    **proof.model_dump(),
                    confirm=True,
                    operation=ToolPlan(action="schedule", schedule=plan),
                )
                profile_version = app_profiles.confirm_access(db, owner, action, now).version
        elif proof:
            raise conflict()
        elif not same:
            choice = SourceChoice(version=item.version, confirm=True, enabled=True, schedule=plan)
            sources.change(db, owner, row.id, choice, now=now)
        receipts.append(
            spec.ScheduleReceipt(
                id=row.id,
                version=row.version,
                schedule=row.collection_schedule or plan,
                next_collection_at=row.next_collection_at,
                profile_version=profile_version,
            )
        )
    return spec.SavedGroup(category=data.category, items=receipts)
