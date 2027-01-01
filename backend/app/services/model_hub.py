"""Resolve verified models by owner, service, model version and exact purpose."""

import asyncio
import secrets
from dataclasses import dataclass, replace
from time import monotonic
from typing import get_args

from app.core.config import PrivateSettings
from app.core.errors import AppError, conflict
from app.models.model_choices import ModelChoice
from app.repositories import sessions
from app.repositories.owned import snapshot, writing
from app.schemas import model_hub as spec
from app.schemas.contracts import Usage
from app.services import hub_catalog, hub_store, model_choices, voice_hub, voice_selection
from app.services.api_check import _error
from app.services.composer_once import receipt, reserve
from app.tools import api_check, providers
from app.tools.accounts import guard_dispatch
from app.tools.documents import protect_credentials

TASKS = get_args(spec.Task)
TITLES = {
    "chat": "本机检索",
    "text": "本机摘录",
    "vision": "本机原图回查",
    "retrieval": "本机全文检索",
    "rerank": "本机逐问比对",
    "voice_input": "本机转写",
    "voice_output": "本机朗读",
}
SLOTS = {"voice_input": "hub_input", "voice_output": "hub_output"}
ROWS = tuple(SLOTS.get(t, t) for t in TASKS) + ("voice_input",)


@dataclass(frozen=True, repr=False)
class Route:
    service: str
    model: str
    revision: str
    config: PrivateSettings


def _selected(conn, cfg, task, binding):
    if not cfg.public.metered_allowed or not conn.view.enabled or not conn.key:
        return None
    for item in conn.view.models:
        if task in item.verified and binding == conn.bind(cfg, task, item.id):
            return item.id
    return None


def resolve(state, owner, task, cfg, *, db=None):
    """Resolve immediately before use; a stale selection may never pick a second cloud."""
    hub_store.require_owner(owner)
    if task not in TASKS:
        raise conflict()
    if db is None:
        with snapshot(state.db) as reader:
            return resolve(state, owner, task, cfg, db=reader)
    row = db.get(ModelChoice, (owner, SLOTS.get(task, task)))
    service = hub_store.service_id(row.choice) if row else None
    if not row or (task in model_choices.TASKS and not service):
        return None
    if state.config.read().public.revision != cfg.public.revision:
        raise conflict()
    revision = hub_store.tag(cfg.public.revision, task, row.version, row.binding, row.choice)[:32]
    if service:
        conn = hub_store.get(state.config, cfg, service)
        name = _selected(conn, cfg, task, row.binding)
        if name and not getattr(state, "demonstration", False):
            return Route(service, name, revision, conn.config(cfg, name))
    if (
        task == "voice_output"
        and row.choice == "qwen"
        and cfg.public.metered_allowed
        and cfg.qwen_enabled
        and cfg.qwen_key
        and row.binding == hub_store.tag(task, cfg.public._qwen_binding)
    ):
        return Route("bailian", voice_hub.REALTIME, revision, replace(cfg, api_key=""))
    if task == "chat" and row.choice in ("chatgpt", "deepseek", "api"):
        options = model_choices.options(state, cfg.public, "text", False)
        option = next((o for o in options if o.key == row.choice and o.selectable), None)
        if option and row.binding == model_choices.stamp(task, option, cfg.public):
            return Route("local", row.choice, revision, cfg)
    return Route("local", "local", revision, cfg)


def task_config(state, owner, task, cfg, *, db=None):
    """Scope one call without replacing the settings of other tasks."""
    route = resolve(state, owner, task, cfg, db=db)
    if route and route.service != "local":
        return route.config
    return cfg


def _revision(db, owner, cfg):
    return hub_store.tag("hub.v1", cfg.public.revision, model_choices.choice_stamp(db, owner, *ROWS))[
        :32
    ]


def _current(state, db, owner, cookie, expected=None):
    hub_store.require_owner(owner)
    cfg = state.config.read()
    if state.demonstration or sessions.active_owner(db, cookie, cfg.invite) != owner:
        raise AppError("login_required", "请重新登录。", 401)
    rev = _revision(db, owner, cfg)
    if expected is not None and rev != expected:
        raise conflict()
    return cfg, rev


def _local(state, db, owner, cfg, task):
    options = [spec.LocalOption(id="local", label=TITLES[task], selectable=True)]
    row = db.get(ModelChoice, (owner, SLOTS.get(task, task)))
    chosen, stale = "local", False
    if task in ("chat", "text", "vision", "retrieval", "rerank"):
        # This summary never starts OCR, probes a subscription or compiles a vector runtime.
        for item in model_choices.options(state, cfg.public, "text" if task == "chat" else task, False):
            if item.key in {"local", "off"} or item.key == "api" and not (row and row.choice == "api"):
                continue
            if item.key in ("ocr", "embedding"):
                options.append(
                    spec.LocalOption(id=item.key, label=item.label + " · 保存时核对", selectable=True)
                )
            elif item.selectable:
                options.append(
                    spec.LocalOption(
                        id=item.key, label=item.label + " · " + item.model, selectable=True
                    )
                )
            if row and item.key == row.choice:
                if item.key in ("ocr", "embedding") or (
                    item.selectable and row.binding == model_choices.stamp(task, item, cfg.public)
                ):
                    chosen = item.key
                else:
                    stale = True
    if task == "voice_input" and not row:
        prior = voice_selection._load(db, state.config, owner)
        if prior.preferred != "local":
            qwen = prior.preferred == "qwen"
            bound = cfg.public._qwen_binding if qwen else cfg.public._api_binding
            if (
                (cfg.qwen_enabled if qwen else cfg.public.enabled)
                and cfg.public.metered_allowed
                and prior.verified_revision in (bound, cfg.public.revision)
            ):
                chosen = prior.preferred
                options.append(
                    spec.LocalOption(id=chosen, label="原语音输入 · " + prior.model, selectable=True)
                )
            else:
                stale = True
    if task == "voice_output" and cfg.qwen_key and cfg.qwen_enabled and cfg.public.metered_allowed:
        options.append(spec.LocalOption(id="qwen", label="原千问语音 · 单独确认", selectable=True))
        if row and row.choice == "qwen":
            if row.binding == hub_store.tag(task, cfg.public._qwen_binding):
                chosen = "qwen"
            else:
                stale = True
    return options, chosen, stale


def _view(state, db, owner, cfg, rev):
    conns = {service: hub_store.get(state.config, cfg, service) for service in hub_store.installed(cfg)}
    tasks = []
    for task in TASKS:
        opts, model, fallback = _local(state, db, owner, cfg, task)
        row = db.get(ModelChoice, (owner, SLOTS.get(task, task)))
        service = "local"
        saved = hub_store.service_id(row.choice) if row else None
        if saved:
            verified = _selected(conns[saved], cfg, task, row.binding) if saved in conns else None
            if verified:
                service, model = saved, verified
            else:
                model, fallback = "local", True
        tasks.append(
            spec.Selected(
                task=task, service=service, model=model, local_options=opts, fallback=fallback
            )
        )
    return spec.Hub(
        revision=rev,
        config_revision=cfg.public.revision,
        metered_allowed=cfg.public.metered_allowed,
        services=[c.view for c in conns.values()],
        tasks=tasks,
    )


def inspect(state, owner, cookie):
    with snapshot(state.db) as db, state.config.lock:
        cfg, rev = _current(state, db, owner, cookie)
        with protect_credentials(cfg):
            return _view(state, db, owner, cfg, rev)


def _not_ready():
    return AppError("model_not_ready", "请先启用服务并验证用于该任务的模型。", 409)


def _store_choice(db, owner, task, choice, binding):
    key = SLOTS.get(task, task)
    row = db.get(ModelChoice, (owner, key))
    if not row:
        row = ModelChoice(owner_id=owner, task=key, version=1)
    if (row.choice, row.binding) != (choice, binding):
        row.version += 1
        row.choice, row.binding = choice, binding
        db.add(row)
        db.flush()


def save_choices(state, owner, cookie, data):
    with snapshot(state.db) as db:
        _current(state, db, owner, cookie, data.revision)
    # Never compile or launch a local capability while holding a writer lock.
    ocr = (
        any(i.service == "local" and i.task == "vision" and i.model == "ocr" for i in data.items)
        and model_choices.ocr_available()
    )
    vectors = (
        model_choices.vector_available(state)
        if any(
            i.service == "local" and i.task in ("retrieval", "rerank") and i.model == "embedding"
            for i in data.items
        )
        else None
    )
    with writing(state.db) as db, state.config.lock:
        cfg, rev = _current(state, db, owner, cookie, data.revision)
        with protect_credentials(cfg):
            hub = _view(state, db, owner, cfg, rev)
            for item in data.items:
                task, model = item.task, item.model
                if item.service != "local":
                    conn = hub_store.get(state.config, cfg, item.service)
                    binding = conn.bind(cfg, task, model)
                    if _selected(conn, cfg, task, binding) != model:
                        raise _not_ready()
                    _store_choice(db, owner, task, hub_store.choice_key(item.service), binding)
                    continue
                old = next(t for t in hub.tasks if t.task == task)
                if not any(o.id == model and o.selectable for o in old.local_options):
                    raise _not_ready()
                if task in ("voice_input", "voice_output"):
                    if model == "api" or (model == "qwen" and task == "voice_input"):
                        if old.service != "local" or old.model != model:
                            raise _not_ready()
                        continue
                    binding = hub_store.tag(
                        task, cfg.public._qwen_binding if model == "qwen" else "local"
                    )
                else:
                    options = model_choices.options(
                        state, cfg.public, "text" if task == "chat" else task, ocr, vectors
                    )
                    option = next((o for o in options if o.key == model and o.selectable), None)
                    if not option:
                        raise _not_ready()
                    binding = model_choices.stamp(task, option, cfg.public)
                _store_choice(db, owner, task, model, binding)
            updated, next_rev = _current(state, db, owner, cookie)
            if updated.public.revision != cfg.public.revision:
                raise conflict()
            return _view(state, db, owner, updated, next_rev)


def _check(state, owner, cookie, revision):
    with snapshot(state.db) as db:
        return _current(state, db, owner, cookie, revision)[0]


def _ticket(cookie, cfg, conn, rev):
    return hub_store.tag(
        sessions.digest(cookie, cfg.invite),
        rev,
        conn.view.id,
        conn.view.base_url,
        conn.view.name,
        conn.key,
    )


def catalog(state, owner, cookie, data):
    with snapshot(state.db) as db, state.config.lock:
        cfg, rev = _current(state, db, owner, cookie, data.revision)
        old = hub_store.get(state.config, cfg, data.service)
        conn = hub_store.draft(old, cfg, data)
    draft = conn.config(cfg, "models")

    def check():
        _check(state, owner, cookie, rev)

    try:
        with reserve(state.voice_input_lock), guard_dispatch(check), protect_credentials(draft):
            raw = asyncio.run(api_check.directory(draft))
            rows = hub_catalog.entries(
                raw, data.service, (*cfg.secrets, conn.key), base_url=conn.view.base_url
            )
            rows = hub_catalog.combine(
                data.service,
                old.view.models,
                rows,
                [],
                cfg.secrets,
                old.key == conn.key and old.view.base_url == conn.view.base_url,
            )
    except AppError:
        raise
    except providers.ProviderError as error:
        check()
        raise _error(error.args[0] if error.args else None) from None
    except Exception:
        check()
        raise _error(None) from None
    with state.config.lock:
        check()
        now = monotonic()
        # A short-lived draft is not a saved service and contains no credential.
        tickets = state.hub_tickets
        for key, value in list(tickets.items()):
            if value[0] <= now:
                tickets.pop(key, None)
        if len(tickets) >= 8:
            tickets.pop(next(iter(tickets)))
        token = secrets.token_hex(32)
        tickets[token] = (now + 600, _ticket(cookie, cfg, conn, rev), rows)
        return spec.Catalog(revision=rev, service=data.service, models=rows, ticket=token)


def save_service(state, owner, cookie, data):
    with writing(state.db) as db, state.config.lock:
        cfg, rev = _current(state, db, owner, cookie, data.revision)
        old = hub_store.get(state.config, cfg, data.service)
        with protect_credentials(cfg):
            if data.clear:
                if not old.view.has_key or data.base_url != old.view.base_url:
                    raise conflict()
                conn = old
            else:
                conn = hub_store.draft(old, cfg, data)
                same = bool(
                    old.key == conn.key and old.view.base_url == conn.view.base_url and old.generation
                )
                if not same and not data.ticket and not data.manual:
                    raise _not_ready()
                incoming = old.view.models if same else []
                if data.ticket:
                    receipt_data = state.hub_tickets.get(data.ticket)
                    if (
                        not receipt_data
                        or receipt_data[0] <= monotonic()
                        or receipt_data[1] != _ticket(cookie, cfg, conn, rev)
                    ):
                        raise conflict()
                    incoming = receipt_data[2]
                keep = same and old.view.enabled == data.enabled
                if old.legacy and not data.ticket and not data.manual:
                    # The pre-1.6 endpoint has no saved directory. It may be
                    # stopped before the first catalog request.
                    if not same or (not old.view.enabled and data.enabled):
                        raise _not_ready()
                    rows = []
                else:
                    manual = data.manual
                    if manual is None and same:
                        # Turning a service off keeps its typed IDs. Only the
                        # proofs are invalidated. A new key starts empty.
                        manual = [
                            spec.HubManual(id=m.id, task=t)
                            for m in old.view.models
                            for t in (m.tasks if m.manual else m.extra)
                        ]
                    rows = hub_catalog.combine(
                        data.service, old.view.models, incoming, manual, (*cfg.secrets, conn.key), keep
                    )
                conn = replace(
                    conn,
                    generation=old.generation if keep else secrets.token_hex(16),
                    view=conn.view.model_copy(update={"models": rows, "enabled": data.enabled}),
                )
            _current(state, db, owner, cookie, rev)
            # A removed capability may later reappear under the same ID.
            # Re-probing it must not restore a previous dispatch decision.
            for task in TASKS:
                row = db.get(ModelChoice, (owner, SLOTS.get(task, task)))
                if not row or hub_store.service_id(row.choice) != data.service:
                    continue
                if _selected(old, cfg, task, row.binding) and (
                    data.clear or not _selected(conn, cfg, task, row.binding)
                ):
                    _store_choice(
                        db, owner, task, row.choice, hub_store.tag("inactive", secrets.token_hex(16))
                    )
            hub_store.put(state.config, cfg, conn, clear=data.clear)
            if data.ticket:
                state.hub_tickets.pop(data.ticket, None)
    return inspect(state, owner, cookie)


def _probe(task, conn, model, cfg, check):
    if task in ("voice_input", "voice_output"):
        voice_hub.probe(conn.view.id, model, task, cfg, check)
    elif task in ("chat", "text"):
        asyncio.run(api_check.verify_text(cfg, "SZ" + secrets.token_hex(5), Usage()))
    else:
        from app.tools import model_tasks

        model_tasks.probe(cfg, task)


def verify(state, owner, cookie, data):
    with snapshot(state.db) as db, state.config.lock:
        cfg, rev = _current(state, db, owner, cookie, data.revision)
        if not cfg.public.metered_allowed or not data.accept_metered:
            raise AppError("probe_confirmation", "请先允许按量调用，再确认本次验证。", 409)
        conn = hub_store.get(state.config, cfg, data.service)
        item = next((m for m in conn.view.models if m.id == data.model), None)
        if (
            not conn.view.enabled
            or not item
            or data.task not in item.tasks
            or data.task in item.verified
        ):
            raise _not_ready()
        scoped = conn.config(cfg, item.id)

    def check():
        _check(state, owner, cookie, rev)

    denied = False
    try:
        with reserve(state.voice_input_lock), receipt(state, owner, data.request_id, "model_hub_probe"):
            check()
            with guard_dispatch(check), protect_credentials(scoped):
                _probe(data.task, conn, item.id, scoped, check)
            check()
    except AppError:
        raise
    except providers.ProviderError as exc:
        check()
        reason = exc.args[0] if exc.args else None
        if reason != "model_denied":
            raise _error(reason) from None
        denied = True
    except Exception:
        check()
        raise _error(None) from None
    with writing(state.db) as db, state.config.lock:
        _current(state, db, owner, cookie, rev)
        item.denied = [t for t in item.denied if t != data.task]
        (item.denied if denied else item.verified).append(data.task)
        hub_store.put(state.config, cfg, conn)
    return inspect(state, owner, cookie)
