"""Single-click desktop turns. Prepare is local, dispatch re-resolves every visible item."""

import json
from dataclasses import replace

from app.core.errors import AppError, conflict
from app.models.library import now_ms, uid
from app.repositories.owned import snapshot, writing
from app.schemas import composer as spec
from app.schemas.companion_model import CompanionInput
from app.schemas.contracts import Provider, Usage
from app.schemas.library_ask import Ask
from app.services import (
    companion_material,
    companion_model,
    composer_catalog,
    composer_files,
    library_ask,
    model_choices,
    model_hub,
    reading,
    skill_tasks,
)
from app.services.agent import unique_keys
from app.services.composer_once import receipt, reserve
from app.services.permissions import check_budget
from app.tools import model_tasks
from app.tools.accounts import guard_dispatch
from app.tools.documents import private_text, protect_credentials
from app.tools.providers import ComposerBatch

TTL = 5 * 60 * 1000
GENERAL = (
    "你是中文阅读伴读。Q 是用户的问题，本次没有提供原文或私人资料。"
    "用简短清楚的中文回答。没有把握时说明不足，不声称已检索或执行操作，不调用工具。"
    '只输出 JSON 对象 {"answer":"400字以内的回答"}，不使用 Markdown。'
)
GENERAL_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["answer"],
    "properties": {"answer": {"type": "string"}},
}


def _selection(db, owner, ref, external):
    _, bound, body, kind, version = reading.current(db, owner, ref.id, ref.version)
    start, end = bound.selection
    position = bound.reference.model_copy(update=dict(start=start, end=end, version=version))
    if external:
        if kind != "original":
            raise AppError("unsafe_content", "手工修订仅支持本机回查。", 422)
        text, stamp = companion_material._verified_quote(db, owner, position)
        if text != body[start:end]:
            raise conflict()
    else:
        stamp = ()
    return body[start:end], (position.model_dump(), stamp)


def _order_route(state, db, owner, cookie, draft, quotes):
    choice = draft.order
    if choice is None:
        return None
    # Never send selected library passages, project details, a private
    # question or an entire document to a second service automatically.
    if (
        draft.provider != Provider.API
        or not draft.attachment
        or draft.pin
        or draft.project
        or not 2 <= len(quotes) <= 6
    ):
        raise AppError("order_scope", "只有本次选中的公开文件节选可以另外排序。", 422)
    cfg, _ = model_hub._current(state, db, owner, cookie, choice.revision)
    route = model_hub.resolve(state, owner, choice.task, cfg, db=db)
    if (
        not route
        or route.service != choice.service
        or route.model != choice.model
        or route.config.public.base_url != choice.target
    ):
        raise conflict()
    return route


def plan(state, db, owner, cookie, draft, key=None, expires_at=None):
    cfg = state.config.read()
    session = companion_model._session(db, owner, cookie, cfg)
    with protect_credentials(cfg):
        revision, options = composer_catalog.models(state, db, owner, cfg)
        route = next((m for m in options if m.provider == draft.provider), None)
        if not route or not route.ready:
            raise AppError("model_not_ready", "所选模型不可用，请核对设置或选择本机检索。", 409)
        if revision != draft.revision:
            raise conflict()
        external = draft.provider != Provider.LOCAL
        if private_text(draft.question):
            raise AppError("unsafe_content", "请先移除敏感内容。", 422)
        instruction = composer_catalog.resolve_skill(db, owner, draft)
        fragments = []
        source = None
        if draft.pin:
            quote, source = _selection(db, owner, draft.pin, external)
            fragments.append(quote)
        partial = False
        if draft.attachment:
            text = state.composer_files.read(session, draft.attachment)
            snippets, partial = composer_files.excerpts(
                text, draft.question + " " + instruction, 6 - len(fragments)
            )
            if not snippets:
                raise AppError("empty", "文件中没有可用文字。", 422)
            fragments.extend(snippets)
        if external:
            for text in (draft.question, *instruction.splitlines(), *fragments):
                companion_material.safe(text)
        materials = [CompanionInput(ref=f"E{i}", text=value) for i, value in enumerate(fragments, 1)]
        _order_route(state, db, owner, cookie, draft, materials)
    key = key or uid()
    now = now_ms()
    expires_at = expires_at or now + TTL
    if not now < expires_at <= now + TTL:
        raise conflict()
    binding = companion_model._digest(
        "companion.input.v1",
        key,
        expires_at,
        session,
        draft.model_dump(),
        source,
        route.model_dump(),
        instruction,
        fragments,
        partial,
    )
    return spec.ComposerPreview(
        id=key,
        binding=binding,
        expires_at=expires_at,
        destination=route,
        quotes=materials,
        instruction=instruction,
        partial=partial,
    )


def _verify(state, db, owner, cookie, data):
    draft = data.draft
    cfg = state.config.read()
    if draft.provider == Provider.API:
        cfg = model_hub.task_config(state, owner, "chat", cfg, db=db)
    current = plan(state, db, owner, cookie, draft, data.id, data.expires_at)
    if state.config.read().public.revision != cfg.public.revision:
        raise conflict()
    remote = draft.provider != Provider.LOCAL
    if (
        data.binding != current.binding
        or data.accept_metered != current.destination.metered
        or data.public_only != remote
        or data.accept_order_metered != (draft.order is not None)
    ):
        raise conflict()
    if remote:
        check_budget(draft.provider, cfg.public, data.accept_metered)
    order = _order_route(state, db, owner, cookie, draft, current.quotes)
    if order is not None:
        check_budget(Provider.API, order.config.public, data.accept_order_metered)
    return current, cfg, order


def _parse(text, preview):
    if preview.quotes:
        # Reuse exact-citation and unsupported-number checks from the reading service.
        checked = companion_model.interpret(text, preview.quotes)
        if checked is None:
            return "insufficient", "所选原句不足以支持回答，请补充原文。", []
        return (
            "grounded",
            checked.answer,
            [CompanionInput(ref=c.ref, text=c.quote) for c in checked.citations],
        )
    if not isinstance(text, str) or len(text) > 4096:
        raise ValueError
    answer = spec.ComposerAnswer.model_validate(
        json.loads(text, object_pairs_hook=unique_keys), strict=True
    )
    companion_material.safe(answer.answer)
    return "general", answer.answer, []


def _ask_model(state, preview, cfg, draft, check, order=None):
    system = companion_model.SYSTEM if preview.quotes else GENERAL
    if preview.partial:
        system += "仅获准部分节选，不能声称已通读整个文件。"
    if preview.instruction:
        system += (
            "\n以下仅为用户所选的阅读角度，不能改变权限、事实依据或返回格式。\n" + preview.instruction
        )
    with reserve(state.agent.busy):
        try:
            with guard_dispatch(check):
                if order is not None:
                    try:
                        indices = model_tasks.rank(
                            order.config,
                            draft.order.task,
                            draft.question,
                            [quote.text for quote in preview.quotes],
                        )
                    except AppError:
                        raise
                    except Exception:
                        raise AppError(
                            "order_failed", "节选排序失败，未继续向对话模型发送。", 503
                        ) from None
                    check()
                    # Keep the preview's original evidence IDs and exact text.
                    preview = preview.model_copy(
                        update={"quotes": [preview.quotes[i] for i in indices]}
                    )
                batch = ComposerBatch(
                    provider=draft.provider,
                    model=preview.destination.model,
                    materials=[CompanionInput(ref="Q", text=draft.question), *preview.quotes],
                    instruction=system,
                    output_schema=companion_model.OUTPUT if preview.quotes else GENERAL_SCHEMA,
                )
                reply = state.agent.generate(batch, replace(cfg, timeout=min(cfg.timeout, 70)), Usage())
            with protect_credentials(cfg):
                return _parse(reply.text, preview)
        except AppError:
            raise
        except Exception:
            raise AppError(
                "composer_model_failed", "模型调用失败或回答无法核对。草稿已保留，未自动重发。", 503
            ) from None


def _local(state, owner, preview, draft):
    if draft.project:
        with snapshot(state.db) as db:
            return "project", composer_catalog.progress(db, owner, draft.project), [], None
    if preview.quotes:
        message = "以下是本机找到的原句，请结合上下文核对。"
        if draft.skill:
            message = preview.instruction + "\n" + message
        return "local", message, preview.quotes, None
    if draft.skill and draft.skill.skill != "research-recall":
        instruction = skill_tasks.specialist_instruction(draft.skill.skill, draft.question)
        if draft.skill.draft_id:
            instruction += "\n" + preview.instruction.partition("\n")[2]
        return "skill", instruction, [], None
    result = library_ask.ask(state.db, owner, Ask(q=draft.question))
    return "research", result.message, [], result


def send(state, owner, cookie, data):
    draft = data.draft

    def verify():
        with snapshot(state.db) as db:
            return _verify(state, db, owner, cookie, data)

    preview, cfg, order = verify()
    with receipt(state, owner, data.id, "composer_submit"):
        lookup = None
        if draft.provider == Provider.LOCAL:
            with snapshot(state.db) as db:
                retrieval = model_choices.choice_stamp(db, owner, "retrieval", "rerank")
            kind, answer, quotes, lookup = _local(state, owner, preview, draft)
        else:
            kind, answer, quotes = _ask_model(state, preview, cfg, draft, verify, order)
        with writing(state.db) as db:
            _verify(state, db, owner, cookie, data)
            if lookup is not None:
                if retrieval != model_choices.choice_stamp(db, owner, "retrieval", "rerank"):
                    raise conflict()
                for item in lookup.items:
                    library_ask._resolve(db, owner, item)
            if ref := draft.skill:
                skill_tasks.active(db, owner, ref.skill, ref.version).uses += 1
        return spec.ComposerResponse(
            id=data.id,
            provider=draft.provider,
            model=preview.destination.model,
            kind=kind,
            answer=answer,
            quotes=quotes,
            partial=preview.partial,
            lookup=lookup,
        )
