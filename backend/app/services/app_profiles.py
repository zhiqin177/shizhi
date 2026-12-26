"""Classifying an application never opens files or creates collection tasks."""

import re
from pathlib import Path

from sqlalchemy import select

from app.core.errors import AppError, conflict
from app.models.app_profiles import AppProfile
from app.models.library import Project, Source
from app.repositories.audit import log
from app.repositories.owned import owned
from app.schemas import app_profiles as spec
from app.schemas.collection import Manual, parse_plan
from app.schemas.library import SourceChoice
from app.services import discovery, sources
from app.services.research import digest, normalized
from app.tools.documents import AI_EXPORTS, authorized_location, private_text

SCOPES = {
    "research": ("ai_file", "研究问答", "仅所选的一份问答导出文件，缺少回答时保留问题。"),
    "progress": ("progress_file", "项目进度", "仅为已跟进项目选择的一份进度文件，变动须本人核对。"),
    "reports": ("reports", "资讯报告", "仅指定收件箱里的报告，不读取其他目录。"),
}


def source_for(db, row):
    if not row.source_id:
        return None
    source = owned(db, Source, row.owner_id, row.source_id)
    if source.app_key != sources.PROFILE_PREFIX + row.id or source.kind != SCOPES[row.purpose][0]:
        raise conflict()
    return source


def card(row, source):
    return spec.AppProfileCard(
        id=row.id,
        version=row.version,
        name=row.name,
        app=row.app,
        purpose=row.purpose,
        scope=SCOPES[row.purpose][2],
        schedule=row.schedule,
        readable=source is not None,
        collecting=bool(source and source.enabled),
        source_id=row.source_id,
        source_version=source.version if source else None,
        project_id=source.project_id if source else None,
    )


def listing(db, owner):
    pairs = db.execute(
        select(AppProfile, Source)
        .outerjoin(Source, (Source.id == AppProfile.source_id) & (Source.owner_id == owner))
        .where(AppProfile.owner_id == owner)
        .order_by(AppProfile.created_at, AppProfile.id)
    )
    return [card(row, source) for row, source in pairs]


def preview(state, db, owner, data):
    """Bind the confirmation to the displayed name, scope, previous grant and current versions."""
    label = normalized(data.name)
    if (
        not re.fullmatch(r"[\w ·+.()（）-]+", label)
        or not any(c.isalnum() for c in label)
        or re.fullmatch(r"\+?(?:\d[ ()-]*){7,}", label)
        or re.search(r"(?:^| )www\.", label)
        or private_text(data.name)
        or private_text(label)
    ):
        raise AppError("invalid_name", "请仅填写应用显示名称，不要包含路径、账号或凭据。", 422)
    old = owned(db, AppProfile, owner, data.profile_id, data.version) if data.profile_id else None
    app = old.app if old else data.app
    origin = "本人手动添加"
    if old:
        origin = "此前从所选位置发现" if app else origin
    elif app:
        scan = discovery.require(state, db, owner, data.discovery_version)
        if not scan.scan_enabled or not discovery.selected(scan) or app not in scan.apps:
            raise conflict()
        title = discovery.title_of(scan.apps[app])
        if private_text(title) or any(c in title for c in "/\\@:"):
            raise AppError("invalid_choice", "请改用不含路径或账号的手动名称。", 422)
        origin = f"在勾选的位置中发现「{title}」"
    match = AppProfile.normalized_name == label
    if app:
        match = match | (AppProfile.app == app)
    query = select(AppProfile.id).where(AppProfile.owner_id == owner, match)
    if old:
        query = query.where(AppProfile.id != old.id)
    if db.scalar(query) or any(
        (app and key == app) or sources.legacy_app_name(name) == label
        for name, key in db.execute(
            select(Source.label, Source.app_key).where(Source.owner_id == owner)
        )
        if key and not key.startswith(sources.PROFILE_PREFIX)
    ):
        raise AppError("already_classified", "这项应用已添加，请核对现有来源。", 409)
    if old and (old.name, old.purpose) == (data.name, data.purpose):
        raise AppError("no_change", "归类和名称没有变化。", 422)
    source = source_for(db, old) if old else None
    fields = dict(
        name=data.name,
        purpose=data.purpose,
        basis=origin + "，用途由本人指定。",
        scope=SCOPES[data.purpose][2],
        schedule=old.schedule if old else {"mode": "manual"},
        impact="保留时间计划，撤销旧范围的读取授权并停止收件。已有资料保留，需重新选择范围。"
        if old
        else "只保存归类，未允许读取，也未开启收件。",
    )
    token = digest(
        "app.classification.v1",
        owner,
        data.profile_id,
        data.version,
        app,
        data.discovery_version,
        source.id if source else None,
        source.version if source else None,
        fields,
    )
    return spec.ClassificationPreview(preview_id=token, **fields)


def detach(db, row):
    source = source_for(db, row)
    if source:
        sources.stop_runs(db, source)
        source.enabled = source.automatic = False
        source.next_collection_at = None
        source.touch()
        row.source_id = None


def confirm(state, db, owner, data):
    detail = preview(state, db, owner, data)
    if detail.preview_id != data.preview_id:
        raise conflict()
    if data.profile_id:
        row = owned(db, AppProfile, owner, data.profile_id, data.version)
        detach(db, row)
        row.touch()
    else:
        row = AppProfile(owner_id=owner, app=data.app, schedule=detail.schedule.model_dump())
        db.add(row)
    row.name, row.normalized_name, row.purpose = data.name, normalized(data.name), data.purpose
    db.flush()
    log(db, owner, "app_profile", "classified", row.id)
    return card(row, None)


def bind(db, row, data, now):
    kind, title, _ = SCOPES[row.purpose]
    if row.source_id:
        raise AppError("scope_exists", "请先停用原有读取范围，再单独授权。", 409)
    if (kind == "progress_file") != bool(data.project_id):
        raise AppError("invalid_target", "只有项目进度需要选择已跟进的项目。", 422)
    if data.project_id:
        owned(db, Project, row.owner_id, data.project_id, data.project_version)
        sources.check_project(db, row.owner_id, data.project_id)
    if kind == "ai_file" and Path(data.location).suffix.lower() not in AI_EXPORTS:
        raise AppError("invalid_export", "请单独选择一份 JSON、JSONL 或 NDJSON 问答导出文件。", 422)
    path = authorized_location(data.location, kind)
    identity = digest("path", normalized(str(path)))
    key = sources.PROFILE_PREFIX + row.id
    label = row.name + " · " + title
    # A revoked source retains provenance. Reuse only an identical grant to this same profile.
    source = db.scalar(select(Source).filter_by(owner_id=row.owner_id, identity=identity))
    if source:
        if (source.app_key, source.kind, source.project_id, source.location, source.enabled) != (
            key,
            kind,
            data.project_id,
            str(path),
            False,
        ):
            raise AppError("already_selected", "此位置已用于其他来源，请选择独立位置。", 409)
        source.label = label
        source.touch()
    else:
        scope = discovery.Scope(kind, str(path), False, Manual(mode="manual"), data.project_id)
        result = sources.create(
            db, row.owner_id, scope, app_key=key, label=label, now=now, enabled=False
        )
        source = owned(db, Source, row.owner_id, result.id)
    row.source_id = source.id
    return source


def change(db, owner, key, data, now):
    row = owned(db, AppProfile, owner, key, data.version)
    source = source_for(db, row)
    if isinstance(data, spec.ReadPermission):
        if data.enabled:
            source = bind(db, row, data, now)
        elif source:
            detach(db, row)
            source = None
        else:
            raise conflict()
        action = "read_grant" if data.enabled else "read_revoke"
    else:
        if isinstance(data, spec.ProfilePlan):
            row.schedule = data.schedule.model_dump()
            collecting = bool(source and source.enabled)
            action = "plan"
        else:
            if not source:
                raise AppError("permission_required", "请先单独允许这个来源的读取范围。", 409)
            collecting = data.enabled
            action = "start" if collecting else "stop"
        if source:
            plan = parse_plan(row.schedule) if collecting else None
            choice = SourceChoice(
                version=source.version, confirm=True, enabled=collecting, schedule=plan
            )
            sources.change(db, owner, source.id, choice, now=now, via_profile=True)
    row.touch()
    log(db, owner, "app_profile", action, row.id)
    db.flush()
    return card(row, source)
