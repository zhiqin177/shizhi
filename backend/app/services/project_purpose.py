"""Draft a purpose from exactly two public strings. No project files or progress fields."""

import json
import re
import unicodedata
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

from sqlalchemy import delete, select

from app.core.config import ALLOWED_MODEL
from app.core.errors import AppError, conflict
from app.models.library import Project, now_ms, uid
from app.models.skill_authoring import Authoring
from app.repositories import sessions
from app.repositories.audit import log
from app.repositories.owned import owned, snapshot, writing
from app.schemas import project_purpose as spec
from app.schemas.contracts import Category, Material, Provider, Usage
from app.services import model_choices, model_hub, projects
from app.services.agent import unique_keys
from app.services.organizer import NUMBERS, PRIVATE
from app.services.permissions import HIDDEN, METERED, UNSAFE, check_budget
from app.services.research import INJECTION
from app.services.skill_authoring import MAX_OPEN, TTL
from app.tools.accounts import guard_dispatch
from app.tools.documents import private_text, protect_credentials
from app.tools.providers import AuthorBatch

SYSTEM = (Path(__file__).parent / "prompts/project_purpose.v1.txt").read_text(encoding="utf8").strip()
OUTPUT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["intro"],
    "properties": {"intro": {"type": "string"}},
}
PURPOSE = "project.purpose.v1"
# The Skill service uses 64 hexadecimal characters. A tagged receipt cannot
# belong to that namespace, including when cancelling with only an ID.
TAG = "p1:"
_BLOCK = re.compile(
    r"[{}<>\\\x60]|(?:^|[\s:（(])[.~]?/|www\.|(?:[a-z0-9-]+\.)+(?:com|net|org|cn|io|ai|dev|local|internal|example|test|invalid)\b"
    r"|[.]{1,2}/|[\w.-]+/[\w.-]+\.[a-z0-9]{1,12}\b|(?:^|\s)~/|[a-z]+://"
    r"|密码|密钥|口令|令牌|邀请码|账号|内部资料|不可外发|私密|通讯录|调用工具|执行命令"
    r"|(?:password|api[ _-]?key|access[ _-]?token|cookie|bearer)\b",
    re.I,
)
_PROGRESS = re.compile(
    r"(?:已|已经|即将|预计|计划|尚未|正在|处于|进入|即将进入|待|未)(?:经|在|正式|基本|全部|部分)?(?:完成|上线|发布|交付|实现|开发|部署|冻结|测试|验收|启动|暂停|收尾|搁置|延期)"
    r"|(?:开发|测试|验收|部署|迭代|进行|实施|筹备)中|(?:当前|目前|现处|正处).{0,10}(?:阶段|状态|进展|进度)"
    r"|(?:进度|阶段|完成度|当前状态|下一步|风险|截止日期)\s*(?:[为是:]|\d)|完成了|完工|已落地|即将推出"
    r"|(?:进度|进展|完成度)(?:良好|顺利|较?高|缓慢|正常|滞后|落后|超前|未知|未定)"
    r"|(?:立项|原型|研发|开发|测试|交付|内测|公测|验收|收尾)阶段|(?:正|已|即将|准备)(?:在|经)?(?:内测|公测|发布|投产|试用)"
    r"|(?:\d+(?:\.\d+)?%|百分之|完成[一二三四五六七八九十]成)"
    r"|\b(?:in (?:progress|development|testing)|(?:is|has been|already|currently) (?:released|launched|completed|deployed|finished|live))\b"
    r"|\b(?:progress|status|deadline)\s*:",
    re.I,
)


class ProjectPurposeBatch(AuthorBatch):
    """The gateway's single-turn authoring transport, with a separate fixed prompt and schema."""


def _public(value):
    # No redaction or rewriting after approval. Check the entire line, including
    # a possible secret spanning the 400-character limit of excerpt sanitizers.
    for text in (value, unicodedata.normalize("NFKC", value)):
        probe = " ".join(text.split())
        if (
            not probe
            or text != text.strip()
            or any(unicodedata.category(c) in ("Cc", "Cf", "Cs", "Co", "Zl", "Zp") for c in text)
            or private_text(text)
            or private_text(probe)
            or any(term in probe for term in HIDDEN)
            or any(pattern.search(probe) for pattern in (PRIVATE, UNSAFE, _BLOCK, INJECTION, _PROGRESS))
        ):
            raise AppError(
                "unsafe_content", "请只填写可公开的项目用途，移除敏感信息、网址、路径和进度。", 422
            )


def _name(db, owner, data):
    # Deliberately project only these two columns. Verification is an existing
    # owner-scoped event, never authorization to run a picker or read files.
    row = db.execute(
        select(Project.name, Project.version).where(
            Project.id == data.project_id, Project.owner_id == owner
        )
    ).one_or_none()
    if row is None:
        raise AppError("not_found", "找不到这个项目。", 404)
    if row.version != data.project_version:
        raise conflict()
    projects.require_folder(db, owner, data.project_id)
    return row.name


def _service(state, db, owner, cfg):
    choice = model_choices.resolve(db, owner, state, cfg.public, "text")
    if choice.selected not in ("chatgpt", "deepseek", "api"):
        raise AppError("model_not_ready", "请先选择文本模型，也可以直接手写用途。", 409)
    provider = Provider(choice.selected)
    option = next(item for item in choice.options if item.key == provider)
    metered = provider in METERED
    if metered and not cfg.public.metered_allowed:
        raise AppError("metered_disabled", "未开启按量调用，可以直接手写用途。", 403)
    if provider == Provider.API:
        if not (cfg.public.enabled and cfg.public.has_key and cfg.public.base_url):
            raise conflict()
        target = cfg.public.base_url
    else:
        account = getattr(getattr(state.accounts, "current", None), provider.value, None)
        if (
            not account
            or not account.authenticated
            or account.state != ("metered" if metered else "available")
            or provider == Provider.CHATGPT
            and option.model != (cfg.public.chatgpt_model or account.model)
        ):
            raise AppError("check_required", "请先核对本机账号和额度，也可以手写用途。", 409)
        target = option.label
    if private_text(target) or private_text(option.model) or not ALLOWED_MODEL.fullmatch(option.model):
        raise conflict()
    return choice.version, dict(provider=provider, target=target, model=option.model, metered=metered)


def _session(state, db, owner, token, cfg):
    if state.demonstration or not projects.folder_required(db):
        raise AppError("permission_denied", "请在本机正式阅读页操作。", 403)
    if sessions.active_owner(db, token, cfg.invite) != owner:
        raise conflict()
    digest = sha256((PURPOSE + ":" + sessions.digest(token, cfg.invite)).encode()).hexdigest()
    return TAG + digest[len(TAG) :]


def _plan(state, db, owner, cfg, data, row):
    with protect_credentials(cfg):
        name = _name(db, owner, data)
        _public(name)
        _public(data.brief)
        version, route = _service(state, db, owner, cfg)
    plan = spec.ProjectPurposePreview(
        id=row.id, name=name, brief=data.brief, expires_at=row.created_at + TTL, **route
    )
    fields = [
        PURPOSE,
        owner,
        row.session_tag,
        data.project_id,
        data.project_version,
        cfg.public.revision,
        cfg.max_tokens,
        version,
        plan.model_dump(mode="json"),
        SYSTEM,
        OUTPUT,
    ]
    return plan, sha256(json.dumps(fields, separators=(",", ":"), sort_keys=True).encode()).hexdigest()


def preview(state, db, owner, token, data):
    cfg = model_hub.task_config(state, owner, "text", state.config.read(), db=db)
    tag = _session(state, db, owner, token, cfg)
    at = now_ms()
    row = Authoring(id=uid(), owner_id=owner, created_at=at, status="preview", session_tag=tag)
    plan, row.binding = _plan(state, db, owner, cfg, data, row)
    # One bounded pool and startup cleanup across both kinds of receipt.
    db.execute(delete(Authoring).where(Authoring.owner_id == owner, Authoring.created_at <= at - TTL))
    active = set(
        db.scalars(
            select(Authoring.id)
            .filter_by(owner_id=owner)
            .where(Authoring.status.in_(("preview", "pending", "done")))
        )
    )
    for key in list(state.author_results):
        if key[0] == owner and key[1] not in active:
            state.author_results.pop(key, None)
    if len(active) >= MAX_OPEN:
        raise AppError("author_busy", "待处理的草稿较多，请先关闭旧预览或稍后再试。", 429)
    db.add(row)
    return plan


def _lookup(state, db, owner, token, key):
    row = owned(db, Authoring, owner, key)
    cfg = model_hub.task_config(state, owner, "text", state.config.read(), db=db)
    if row.session_tag != _session(state, db, owner, token, cfg):
        raise conflict()
    if not 0 <= now_ms() - row.created_at < TTL:
        state.author_results.pop((owner, key), None)
        raise conflict()
    return row, cfg


def _verify(state, db, owner, token, data):
    row, cfg = _lookup(state, db, owner, token, data.id)
    plan, binding = _plan(state, db, owner, cfg, data, row)
    if row.binding != binding:
        raise conflict()
    return row, cfg, plan


def reserve(state, db, owner, token, data):
    row, cfg, plan = _verify(state, db, owner, token, data)
    if row.status != "preview":
        raise conflict()
    check_budget(plan.provider, cfg.public, data.accept_metered)
    if data.accept_metered != plan.metered:
        raise conflict()
    row.status = "pending"
    log(db, owner, "project_purpose_confirm", plan.provider.value, row.id)
    return spec.ProjectPurposeResult(id=row.id, status="pending")


def _request(plan):
    return ProjectPurposeBatch(
        provider=plan.provider,
        model=plan.model,
        materials=[
            Material(ref="N1", category=Category.PUBLIC, text=plan.name),
            Material(ref="B1", category=Category.PUBLIC, text=plan.brief),
        ],
        instruction=SYSTEM,
        output_schema=OUTPUT,
    )


def _parse(raw, cfg, plan):
    if not isinstance(raw, str) or len(raw) > 8192:
        raise ValueError("invalid response")
    draft = spec.ProjectPurposeDraft.model_validate(
        json.loads(raw, object_pairs_hook=unique_keys), strict=True
    )
    with protect_credentials(cfg):
        _public(draft.intro)
    if set(NUMBERS.findall(draft.intro)) - set(NUMBERS.findall(plan.name + " " + plan.brief)):
        raise ValueError("unsupported number")
    return draft


def fail(state, owner, key):
    with writing(state.db) as db:
        row = db.scalar(select(Authoring).filter_by(owner_id=owner, id=key))
        if row and row.session_tag.startswith(TAG) and row.status == "pending":
            row.status = "failed"
            state.author_results.pop((owner, key), None)
            log(db, owner, "project_purpose_finish", "failed", key)


def run(state, owner, token, data):
    def active(db):
        row, cfg, plan = _verify(state, db, owner, token, data)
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
        # Recheck after transport setup, immediately before each external write.
        with guard_dispatch(guard):
            reply = state.agent.generate(
                _request(plan), replace(cfg, timeout=min(70, cfg.timeout)), Usage()
            )
        draft = _parse(reply.text, cfg, plan)
        with writing(state.db) as db:
            row, _, _ = active(db)
            state.author_results[owner, row.id] = draft
            row.status = "done"
            log(db, owner, "project_purpose_finish", "done", row.id)
    except Exception:
        fail(state, owner, data.id)
    finally:
        state.agent.busy.release()


def result(state, db, owner, token, data):
    row, _, _ = _verify(state, db, owner, token, data)
    if row.status in ("preview", "delivered"):
        raise conflict()
    status, intro = row.status, None
    if status == "done":
        draft = state.author_results.pop((owner, row.id), None)
        if isinstance(draft, spec.ProjectPurposeDraft):
            intro, row.status = draft.intro, "delivered"
        else:
            status = row.status = "failed"
    return spec.ProjectPurposeResult(id=row.id, status=status, intro=intro)


def cancel(state, db, owner, token, key):
    row, _ = _lookup(state, db, owner, token, key)
    if row.status != "delivered":
        row.status = "cancelled"
        state.author_results.pop((owner, key), None)
    return spec.ProjectPurposeResult(id=key, status="cancelled")
