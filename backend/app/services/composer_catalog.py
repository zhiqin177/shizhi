"""Resolve composer controls from the signed-in desktop's real catalog and grants."""

from sqlalchemy import select

from app.core.errors import AppError, conflict
from app.models.library import Project
from app.models.skill_drafts import SkillDraft
from app.repositories.owned import owned
from app.schemas import composer as spec
from app.schemas.contracts import Provider
from app.services import (
    companion_model,
    hub_store,
    model_choices,
    model_hub,
    reading,
    skill_drafts,
    skill_tasks,
)
from app.services.permissions import METERED
from app.tools.documents import private_text

_LABELS = {"chatgpt": "ChatGPT", "deepseek": "DeepSeek", "api": "自选 API"}


def models(state, db, owner, cfg):
    chat = model_hub.resolve(state, owner, "chat", cfg, db=db)
    labels = _LABELS.copy()
    if chat and hub_store.is_service(chat.service):
        labels["api"] = hub_store.service_name(cfg, chat.service)
        cfg = chat.config
    choices = [
        spec.ComposerModel(
            provider=Provider.LOCAL,
            label="本机检索",
            model="",
            target="本机",
            ready=True,
            metered=False,
            reason="只在本机查找依据",
        )
    ]
    for item in model_choices.options(state, cfg.public, "text", False):
        if item.key not in _LABELS:
            continue
        provider = Provider(item.key)
        try:
            # A revoked hub preference must not silently become an older API.
            if provider == Provider.API and chat and chat.service == "local" and chat.model != "api":
                raise AppError("model_not_ready", "请在对话问答中选择可用的接口。", 409)
            route = companion_model.checked_route(state, cfg, provider, item)
            target = route["target"]
            reason = ""
        except AppError as exc:
            target = ""
            reason = exc.message
        choices.append(
            spec.ComposerModel(
                provider=provider,
                label=labels[item.key],
                model=item.model if not private_text(item.model) else "",
                target=target,
                ready=bool(target),
                metered=provider in METERED,
                reason=reason,
            )
        )
    revision = companion_model._digest(
        "composer.targets.v1",
        cfg.public.revision,
        model_choices.choice_stamp(db, owner, "text", "chat", "retrieval", "rerank"),
        [o.model_dump() for o in choices],
    )
    return revision, choices


def catalog(state, db, owner):
    cfg = state.config.read()
    revision, available = models(state, db, owner, cfg)
    builtins = skill_tasks.catalog(db, owner)
    skills = [
        spec.ComposerSkill(
            skill=b.skill,
            version=b.version,
            name=b.title,
            enabled=b.enabled,
            route=b.route,
            scope=skill_drafts.scope(b.skill).scope,
        )
        for b in builtins
    ]
    # Disabled drafts are still managed in settings. Never show their text in search.
    drafts = db.scalars(
        select(SkillDraft)
        .filter_by(owner_id=owner)
        .where(SkillDraft.generation > 0)
        .order_by(SkillDraft.updated_at.desc(), SkillDraft.id)
        .limit(101)
    ).all()
    for row in drafts[:100]:
        parent = next((b for b in builtins if b.skill == row.skill), None)
        if (
            parent
            and parent.enabled
            and row.generation == parent.version
            and not private_text(row.name)
            and (parent.route != "local" or not private_text(row.question))
        ):
            skills.append(
                spec.ComposerSkill(
                    skill=parent.skill,
                    version=parent.version,
                    draft_id=row.id,
                    draft_version=row.version,
                    enabled=True,
                    name=row.name,
                    route=parent.route,
                    scope=skill_drafts.scope(parent.skill).scope,
                    fixed_question=row.question if parent.route == "local" else None,
                )
            )
    return spec.ComposerOptions(
        revision=revision, models=available, skills=skills, more_skills=len(drafts) > 100
    )


def sources(db, owner, kind):
    if kind == "projects":
        projects = db.scalars(
            select(Project)
            .filter_by(owner_id=owner, state="active")
            .order_by(Project.updated_at.desc(), Project.id)
            .limit(101)
        ).all()
        items = [
            spec.ComposerItem(id=p.id, version=p.version, label=p.name)
            for p in projects[:100]
            if not private_text(p.name)
        ]
        return spec.ComposerSources(items=items, more=len(projects) > 100)
    cards = reading.listing(db, owner, 0, 21)
    items = []
    for card in cards[:20]:
        try:
            pin, bound, body, _, _ = reading.current(db, owner, card.id, card.version)
        except AppError as exc:
            if exc.status not in (404, 409):
                raise
            continue
        start, end = bound.selection
        label = body[start:end]
        if label.strip() and not private_text(label):
            items.append(spec.ComposerItem(id=pin.id, version=pin.version, label=label))
    return spec.ComposerSources(items=items, more=len(cards) > 20)


def resolve_skill(db, owner, draft):
    ref = draft.skill
    if not ref:
        if draft.project:
            raise skill_tasks.wrong_target()
        return ""
    skill_tasks.active(db, owner, ref.skill, ref.version)
    if (ref.draft_id is None) != (ref.draft_version is None):
        raise conflict()
    name, route, focus = skill_tasks.CATALOG[ref.skill]
    if route in ("local", "orca") and draft.provider != Provider.LOCAL:
        raise AppError("skill_local", "个人研究和项目进度仅限本机。", 409)
    if (route == "orca") != bool(draft.project):
        raise skill_tasks.wrong_target()
    if route == "orca":
        if draft.pin or draft.attachment:
            raise AppError("skill_scope", "项目与进度只查所选在研项目，请先移除其他材料。", 409)
        p = skill_tasks.valid_project(db, owner, draft.project.id, draft.project.version)
        instruction = skill_tasks.project_instruction(p)
    elif route == "local":
        instruction = "在本人授权范围内回查研究问题，只列出可以核对的原句与出处。"
    else:
        instruction = f"按「{name}」核对。{focus}？区分现有依据和待核实内容。"
    if ref.draft_id:
        row = owned(db, SkillDraft, owner, ref.draft_id, ref.draft_version)
        if row.skill != ref.skill or row.generation != ref.version:
            raise conflict()
        card = skill_drafts.detail(db, owner, row)
        if route == "local" and card.question != draft.question:
            raise AppError(
                "skill_question_changed",
                "请使用此 Skill 保存的研究问题，或选择「个人研究与积累」。",
                409,
            )
        # Prose can refine a question. It has no authority to select a tool or recipient.
        instruction += "\n" + "\n".join((card.question, card.constraints, card.report_format))
    return instruction


def progress(db, owner, ref):
    project = skill_tasks.valid_project(db, owner, ref.id, ref.version)
    items = [
        ("阶段", project.stage),
        ("下一步", project.next_step),
        ("截止日", project.due),
        ("风险", project.risk),
    ]
    if any(value and private_text(value) for _, value in items):
        raise AppError("unsafe_content", "项目内容需要先在本机核对。", 422)
    return project.name + "\n" + "\n".join(name + "　" + (value or "未提供") for name, value in items)
