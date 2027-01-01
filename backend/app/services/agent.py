import json
import re
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256

import httpx
from pydantic import ValidationError

from app.core.config import Config, secret_in
from app.core.errors import AppError, conflict
from app.models.tables import Job
from app.repositories import jobs
from app.repositories.audit import log
from app.schemas.contracts import (
    ConfirmJob,
    Fault,
    JobView,
    Material,
    NewJob,
    Provider,
    State,
    Summary,
    Usage,
)
from app.services import model_choices, model_hub
from app.services.permissions import (
    HIDDEN,
    METERED,
    UNSAFE,
    check_budget,
    excerpt,
    project_materials,
    verified_examples,
    verified_insights,
)
from app.tools import providers
from app.tools.accounts import AccountMonitor, guard_dispatch, probe

ERRORS = {
    "stale_preview": "预览已失效，请重新核对目标和材料。",
    "interrupted": "服务中断，未自动重复提交。",
    "changed": "服务配置已改变，请重新预览。",
    "unverified": "无法核实本机账号与额度，请重新检查。",
    "unavailable": "未找到对应服务，已改用本机摘录。",
    "auth": "模型服务拒绝验证，请检查配置。",
    "limit": "额度不足或受到限流，没有切换其他服务。",
    "upstream": "模型服务未能完成请求，请核对服务状态。",
    "unreachable": "无法建立安全连接，请检查地址和网络。",
    "timeout": "模型响应超时，未自动重复发送，请先核对用量。",
    "unsafe_address": "目标未通过安全检查，未发送材料。",
    "invalid_response": "模型返回的结构或引用无效，已保留本机摘录。",
    "forbidden_action": "检测到工具动作，结果已拒绝。",
    "internal": "模型服务初始化或处理失败，已保留本机摘录。",
}
PREVIEW_TTL_MS = 30 * 60 * 1000


def expired(created_at, now):
    return not 0 <= now - created_at < PREVIEW_TTL_MS


def require_current(config, revision, created_at):
    if config.read().public.revision != revision:
        raise providers.ProviderError("changed")
    if expired(created_at, time.time_ns() // 1_000_000):
        raise providers.ProviderError("stale_preview")


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def parse_reply(text: str, view: JobView, secrets: tuple[str, ...]) -> tuple[Summary, bool]:
    if not isinstance(text, str) or len(text) > 65536:
        raise ValueError("invalid output")
    plain = text.strip().lstrip("\ufeff")
    fence = re.fullmatch(r"\x60{3}(?:json)?\s*(\{.*\})\s*\x60{3}", plain, re.S | re.I)
    output = json.loads(fence[1] if fence else plain, object_pairs_hook=unique_keys)
    result = Summary.model_validate(output)
    refs = {m.ref for m in view.materials}
    seen = set()
    for item in result.items:
        if not set(item.refs) <= refs or any(x in item.text for x in HIDDEN):
            raise ValueError("invented reference or private data")
        if UNSAFE.search(item.text) or secret_in(item.text, *secrets):
            raise ValueError("unsafe output")
        seen.update(item.refs)
    return result, seen != refs or len(result.items) != len(refs)


class Agent:
    """One preview, one immutable destination, at most one authorized dispatch."""

    def __init__(self, database, config: Config, accounts: AccountMonitor, generate=None):
        self.db = database
        self.config = config
        self.accounts = accounts
        self.generate = generate or providers.generate
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="shizhi-model")
        self.busy = threading.BoundedSemaphore(1)
        jobs.recover(database)

    def close(self):
        self.pool.shutdown(wait=True)

    def _bound_revision(self, owner, settings, provider, model, expected=None):
        # A separate tag for an explicit "use my preference" choice. Legacy / manual jobs
        # continue to use only their immutable configuration revision.
        with self.db() as db:
            selected = model_choices.resolve(db, owner, self, settings, "text", expected=expected)
        if selected.selected != provider:
            raise conflict()
        option = next(o for o in selected.options if o.key == provider)
        if provider != Provider.LOCAL and option.model != model:
            raise conflict()
        parts = [settings.revision, selected.version, provider, model]
        return "p:" + sha256(json.dumps(parts).encode()).hexdigest()[:32]

    def _is_current(self, owner, settings, view, revision):
        if not revision.startswith("p:"):
            return revision == settings.revision
        try:
            return self._bound_revision(owner, settings, view.provider, view.model) == revision
        except AppError:
            return False

    def create(self, owner: str, data: NewJob) -> JobView:
        return self._preview(owner, data, *project_materials(data))

    def library_check(self, owner: str, materials: list[Material]) -> JobView:
        """Internal, non-HTTP regression check. Only the fixed fictional set can enter this path."""
        approved = verified_examples(materials)
        data = NewJob(
            provider=Provider.CHATGPT, categories=["research", "project"], label="研究与进度虚构验证"
        )
        return self._preview(
            owner,
            data,
            approved,
            ["仅问题不作结论。", "未采纳的改期不进入当前进度。"],
            account=probe("chatgpt"),
        )

    def insight_check(self, owner: str, materials: list[Material]) -> JobView:
        """No HTTP entry point. Validate the complete allowlist before any account operation."""
        approved = verified_insights(materials)
        data = NewJob(provider=Provider.CHATGPT, categories=["public"], label="日报虚构验证")
        return self._preview(
            owner,
            data,
            approved,
            ["只核对五条虚构日报，未发送项目、偏好、原文链接和研究记录。"],
            account=probe("chatgpt"),
        )

    def _preview(self, owner, data, materials, skipped, *, account=None) -> JobView:
        cfg = self.config.read()
        if data.preference_version is not None:
            cfg = model_hub.task_config(self, owner, "text", cfg)
        settings = cfg.public
        if secret_in(data.label, *cfg.secrets):
            raise AppError("unsafe_label", "请勿在标签中填写凭据。", 422)
        model, target = "", "仅本机"
        external = data.provider != Provider.LOCAL and bool(materials)
        blocked = None
        current = self.accounts.current
        if data.provider == Provider.CHATGPT:
            gpt = account or (current.chatgpt if current else None)
            model = settings.chatgpt_model or (gpt.model if gpt else "") or ""
            target = "ChatGPT · Codex"
            if external and (not model or not gpt or gpt.state != "available"):
                blocked = Fault(
                    code="check_required", message="请检查本机 ChatGPT 账号和可用额度，再重新预览。"
                )
        elif data.provider == Provider.DEEPSEEK:
            model, target = settings.deepseek_model, "DeepSeek Harness · 按量余额"
            if (
                external
                and settings.metered_allowed
                and (not current or current.deepseek.state != "metered")
            ):
                blocked = Fault(
                    code="check_required", message="请检查本机 DeepSeek 账号和可用余额，再重新预览。"
                )
        elif data.provider == Provider.API:
            model, target = settings.model, settings.base_url or "自填 API"
            if external and not settings.enabled:
                blocked = Fault(
                    code="api_disabled", message="请在自填 API 中保存并启用接口，再重新预览。"
                )
        ready = external and not blocked and (data.provider not in METERED or settings.metered_allowed)
        view = JobView(
            id=uuid.uuid4().hex,
            label=data.label,
            purpose=data.purpose,
            provider=data.provider,
            state=State.FALLBACK if blocked else State.WAITING if external else State.LOCAL,
            created_at=time.time_ns() // 1_000_000,
            revision=uuid.uuid4().hex,
            target=target,
            model=model,
            categories=data.categories,
            materials=materials,
            skipped=skipped,
            local=excerpt(materials),
            summary=None,
            usage=Usage(),
            error=blocked,
            can_confirm=ready,
        )
        binding = settings.revision
        if data.preference_version is not None:
            binding = self._bound_revision(
                owner, settings, view.provider, view.model, data.preference_version
            )
        jobs.add(self.db, owner, view, binding)
        return view

    def display(self, record: Job) -> JobView:
        view = JobView.model_validate(record.payload)
        if view.state == State.WAITING:
            stale = not self._is_current(
                record.owner_id, self.config.read().public, view, record.config_revision
            ) or expired(view.created_at, time.time_ns() // 1_000_000)
            if stale:
                view.can_confirm = False
                view.error = Fault(code="stale_preview", message=ERRORS["stale_preview"])
        return view

    def confirm(self, owner: str, uid: str, consent: ConfirmJob) -> JobView:
        row = jobs.get(self.db, owner, uid)
        view = self.display(row)
        if view.state != State.WAITING or view.revision != consent.revision or view.error:
            raise conflict()
        cfg = self.config.read()
        if row.config_revision.startswith("p:"):
            cfg = model_hub.task_config(self, owner, "text", cfg)
        settings = cfg.public
        if not self._is_current(owner, settings, view, row.config_revision):
            raise conflict()
        try:
            check_budget(view.provider, settings, consent.accept_metered)
        except AppError as exc:
            with self.db.begin() as db:
                log(db, owner, "confirm", exc.code, uid)
            raise
        if not view.can_confirm or not view.materials:
            raise conflict()
        if not self.busy.acquire(blocking=False):
            raise AppError("busy", "另一条摘要正在处理，请完成后再确认。", 409)
        try:
            view.state = State.QUEUED
            view.can_confirm = False
            jobs.transition(self.db, owner, uid, State.WAITING, view, "confirm")
            try:
                self.pool.submit(self._run, owner, view.model_copy(deep=True), row.config_revision)
            except Exception:
                view.state = State.FALLBACK
                view.error = Fault(code="internal", message=ERRORS["internal"])
                jobs.transition(self.db, owner, uid, State.QUEUED, view, "finish")
                raise AppError("unavailable", "摘要服务暂不可用，已保留摘录。", 503) from None
        except Exception:
            self.busy.release()
            raise
        return view

    def _run(self, owner: str, view: JobView, revision: str):
        try:
            view.state = State.RUNNING
            jobs.transition(self.db, owner, view.id, State.QUEUED, view, "start")
            started = time.monotonic()
            error = None
            cfg = None
            try:
                cfg = self.config.read()
                if revision.startswith("p:"):
                    cfg = model_hub.task_config(self, owner, "text", cfg)

                def guard():
                    require_current(self.config, cfg.public.revision, view.created_at)
                    if not self._is_current(owner, cfg.public, view, revision):
                        raise providers.ProviderError("changed")

                # A queued request can outlive the permission or API configuration
                # it was confirmed against. Check even before preparing a provider.
                guard()
                with guard_dispatch(guard):
                    reply = self.generate(view, cfg, view.usage)
                if revision.startswith("p:"):
                    guard()
                view.usage = Usage.model_validate(reply.usage.model_dump())
                result, omissions = parse_reply(reply.text, view, cfg.secrets)
                view.summary = result
                view.usage.structure = "omissions" if omissions else "valid"
                view.state = State.DONE
            except providers.ProviderError as exc:
                error = exc.args[0] if exc.args and exc.args[0] in ERRORS else "internal"
            except (TimeoutError, httpx.TimeoutException):
                error = "timeout"
            except (ValueError, IndexError, KeyError, ValidationError):
                error = "invalid_response"
            except Exception:
                # Never persist or forward third-party exception bodies.
                error = "internal"
            if error:
                view.state = State.FALLBACK
                view.error = Fault(code=error, message=ERRORS[error])
                if error == "invalid_response":
                    view.usage.structure = "invalid"
            if cfg and view.usage.request_id and secret_in(view.usage.request_id, *cfg.secrets):
                view.usage.request_id = None
            view.usage.elapsed_ms = round((time.monotonic() - started) * 1000)
            jobs.transition(self.db, owner, view.id, State.RUNNING, view, "finish")
        finally:
            self.busy.release()
