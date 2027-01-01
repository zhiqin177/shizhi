"""One explicit, revocable model call. Persist authorizations, never unsaved input or prose."""

import json
import unicodedata
from hashlib import sha256
from pathlib import Path

from sqlalchemy import delete, select, update

from app.core.errors import AppError, conflict
from app.models.library import now_ms, uid
from app.models.skill_authoring import Authoring
from app.repositories import sessions
from app.repositories.audit import log
from app.repositories.owned import owned, snapshot, writing
from app.schemas import skill_authoring as spec
from app.schemas import skill_drafts as drafts
from app.schemas.contracts import Category, Material, Provider, Usage
from app.services import model_choices, model_hub, skill_tasks
from app.services.agent import unique_keys
from app.services.permissions import METERED, check_budget, sanitize
from app.tools.accounts import guard_dispatch
from app.tools.documents import protect_credentials
from app.tools.providers import AuthorBatch

SYSTEM = (Path(__file__).parent / "prompts/skill_author.v1.txt").read_text(encoding="utf8").strip()
TTL = 15 * 60 * 1000
MAX_OPEN = 16


def startup(state):
    # A restart cannot imply a new confirmation or recover unsaved generated content.
    state.author_results = {}
    with writing(state.db) as db:
        db.execute(
            update(Authoring)
            .where(Authoring.status.in_(("preview", "pending", "done")))
            .values(status="failed")
        )


def _safe(*strings):
    skill_tasks.check_text(*strings)
    for s in strings:
        plain = unicodedata.normalize("NFKC", s).strip()
        if sanitize(plain, set()) != plain or any(unicodedata.category(ch) == "Cf" for ch in s):
            raise AppError("unsafe_content", "请只填写公开需求，移除联系方式、凭据、路径和网址。", 422)


def availability(state, db, owner):
    # A cached choice is informational, never authority to spend or send.
    cfg = state.config.read().public
    saved = model_choices.view(db, owner, state, cfg, "text", False)
    option = drafts.AuthoringOption
    if state.demonstration:
        return option(state="blocked", message="体验版仅提供模板。")
    if saved.needs_confirmation:
        return option(state="stale", message="服务已变化，请在模型与服务重新确认文本偏好。")
    if saved.selected in ("off", "local"):
        return option(
            state="off", message="使用本机模板。要用 AI 助写，请先在模型与服务中选择文本模型。"
        )
    provider = Provider(saved.selected)
    if provider in METERED and not cfg.metered_allowed:
        return option(state="blocked", message="按量调用未获授权，请使用本机模板。")
    if provider != Provider.API:
        account = getattr(getattr(state.accounts, "current", None), provider.value, None)
        if (
            not account
            or not account.authenticated
            or account.state != ("available" if provider == Provider.CHATGPT else "metered")
            or provider == Provider.CHATGPT
            and not (cfg.chatgpt_model or account.model)
        ):
            return option(state="check", message="请先在模型与授权中核对本机账号和额度。")
    return option(state="ready", message="AI 助写仅接收你确认的类别和公开需求，不读取个人资料。")


def _route(state, db, owner, cfg, data, key, created):
    skill_tasks.active(db, owner, data.skill, data.skill_version)
    title = skill_tasks.CATALOG[data.skill][0]
    with protect_credentials(cfg):
        _safe(data.brief)
    settings = cfg.public
    selected = model_choices.resolve(db, owner, state, settings, "text")
    if selected.selected not in ("chatgpt", "api", "deepseek"):
        raise AppError("model_not_ready", "请先在模型与服务中选择文本模型，或使用本机模板。", 409)
    provider = Provider(selected.selected)
    option = next(x for x in selected.options if x.key == provider)
    current = getattr(state.accounts, "current", None)
    metered = provider in METERED
    if metered and not settings.metered_allowed:
        raise AppError("metered_disabled", "未开启按量调用，可继续使用本机模板。", 403)
    if provider == Provider.API:
        target = settings.base_url
    else:
        account = getattr(current, provider.value, None)
        if (
            not account
            or account.state != ("metered" if metered else "available")
            or not account.authenticated
        ):
            raise AppError("check_required", "请先核对本机账号及额度。也可以使用本机模板。", 409)
        if provider == Provider.CHATGPT and not (settings.chatgpt_model or account.model):
            raise conflict()
        target = option.label
    return spec.AuthorPreview(
        id=key,
        skill=data.skill,
        skill_version=data.skill_version,
        brief=data.brief,
        title=title,
        provider=provider,
        target=target,
        model=option.model,
        metered=metered,
        preference_version=selected.version,
        expires_at=created + TTL,
    )


def _session(db, owner, token, cfg):
    if sessions.active_owner(db, token, cfg.invite) != owner:
        raise conflict()
    # This tag is purpose-separated. It cannot be used in place of a session cookie.
    return sha256(("skill.author.v1:" + sessions.digest(token, cfg.invite)).encode()).hexdigest()


def _fingerprint(plan, cfg, owner, session_tag):
    data = [owner, session_tag, cfg.public.revision, SYSTEM, plan.model_dump(mode="json")]
    return sha256(
        json.dumps(data, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()
    ).hexdigest()


def preview(state, db, owner, token, data):
    cfg = model_hub.task_config(state, owner, "text", state.config.read(), db=db)
    tag = _session(db, owner, token, cfg)
    at = now_ms()
    plan = _route(state, db, owner, cfg, data, uid(), at)
    db.execute(delete(Authoring).where(Authoring.owner_id == owner, Authoring.created_at <= at - TTL))
    active = set(
        db.scalars(
            select(Authoring.id)
            .filter_by(owner_id=owner)
            .where(Authoring.status.in_(("preview", "pending", "done")))
        )
    )
    for k in list(state.author_results):
        if k[0] == owner and k[1] not in active:
            state.author_results.pop(k, None)
    if len(active) >= MAX_OPEN:
        raise AppError("author_busy", "待处理的助写预览较多，请先关闭旧预览或稍后再试。", 429)
    db.add(
        Authoring(
            id=plan.id,
            owner_id=owner,
            created_at=at,
            status="preview",
            session_tag=tag,
            binding=_fingerprint(plan, cfg, owner, tag),
        )
    )
    return plan


def _lookup(state, db, owner, token, key):
    row = owned(db, Authoring, owner, key)
    cfg = model_hub.task_config(state, owner, "text", state.config.read(), db=db)
    if row.session_tag != _session(db, owner, token, cfg) or not 0 <= now_ms() - row.created_at < TTL:
        raise conflict()
    return row, cfg


def verify(state, db, owner, token, data):
    row, cfg = _lookup(state, db, owner, token, data.id)
    plan = _route(state, db, owner, cfg, data, row.id, row.created_at)
    if row.binding != _fingerprint(plan, cfg, owner, row.session_tag):
        raise conflict()
    return row, cfg, plan


def reserve(state, db, owner, token, data):
    row, cfg, plan = verify(state, db, owner, token, data)
    if row.status != "preview":
        raise conflict()
    check_budget(plan.provider, cfg.public, data.accept_metered)
    if plan.metered != data.accept_metered:
        raise conflict()
    row.status = "pending"
    log(db, owner, "skill_author_confirm", plan.provider.value, row.id)
    return spec.AuthorResult(id=row.id, status="pending")


def _request(plan):
    return AuthorBatch(
        provider=plan.provider,
        model=plan.model,
        materials=[
            Material(ref="S1", category=Category.PUBLIC, text=plan.title),
            Material(ref="S2", category=Category.PUBLIC, text=plan.brief),
        ],
        instruction=SYSTEM,
        output_schema={
            "type": "object",
            "additionalProperties": False,
            "properties": {k: {"type": "string"} for k in drafts.Fields.model_fields},
            "required": list(drafts.Fields.model_fields),
        },
    )


def _parse(raw, cfg, skill):
    if not isinstance(raw, str) or len(raw) > 12000:
        raise ValueError("invalid response")
    fields = drafts.Fields.model_validate(json.loads(raw, object_pairs_hook=unique_keys), strict=True)
    with protect_credentials(cfg):
        _safe(*fields.model_dump().values())
    return drafts.Proposal(
        source="assistant",
        draft=drafts.Content(skill=skill, **fields.model_dump()),
        notice="模型助写完成。请核对内容，确认后再保存为默认关闭的 Skill。",
    )


def fail(state, owner, key):
    with writing(state.db) as db:
        row = owned(db, Authoring, owner, key)
        if row.status == "pending":
            row.status = "failed"
            log(db, owner, "skill_author_finish", "failed", key)
        state.author_results.pop((owner, key), None)


def run(state, owner, token, data):
    def active(db):
        row, cfg, plan = verify(state, db, owner, token, data)
        if row.status != "pending":
            raise conflict()
        check_budget(plan.provider, cfg.public, data.accept_metered)
        return row, cfg, plan

    def guard():
        with snapshot(state.db) as db:
            active(db)

    try:
        with snapshot(state.db) as db:
            _, cfg, plan = active(db)
        # Existing connectors re-run this check just before sending, including on connect retry.
        with guard_dispatch(guard):
            reply = state.agent.generate(_request(plan), cfg, Usage())
        proposal = _parse(reply.text, cfg, plan.skill)
        with writing(state.db) as db:
            row, _, _ = active(db)
            state.author_results[owner, row.id] = proposal
            row.status = "done"
            log(db, owner, "skill_author_finish", "done", row.id)
    except Exception:
        # Do not persist provider error bodies, prompts or credentials.
        fail(state, owner, data.id)
    finally:
        state.agent.busy.release()


def result(state, db, owner, token, data):
    row, _, _ = verify(state, db, owner, token, data)
    if row.status in ("preview", "delivered"):
        raise conflict()
    status = row.status
    value = None
    if status == "done":
        value = state.author_results.pop((owner, row.id), None)
        row.status = "delivered" if value is not None else "failed"
        if value is None:
            status = "failed"
    return spec.AuthorResult(id=row.id, status=status, proposal=value)


def cancel(state, db, owner, token, key):
    row, _ = _lookup(state, db, owner, token, key)
    if row.status != "delivered":
        row.status = "cancelled"
        state.author_results.pop((owner, row.id), None)
    return spec.AuthorResult(id=key, status="cancelled")
