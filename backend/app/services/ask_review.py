"""Preview-authenticated review jobs. The provider can only select current citations."""

import json
from dataclasses import dataclass
from hashlib import sha256

from sqlalchemy import select

from app.core.errors import conflict
from app.models.ask_review import AskReview
from app.models.library import Project, ProjectLink
from app.repositories import sessions
from app.repositories.owned import owned, writing
from app.schemas import ask_review as spec
from app.schemas.library_ask import Answer, Ask
from app.services import ask_candidates, ask_signal, library_ask, model_choices
from app.tools import accounts
from app.tools.documents import protect_credentials

MESSAGES = {
    "pending": "正在逐项核对原文。",
    "cancelled": "已取消核对，不再采用本次结果。",
    "unavailable": "这次没能核对，以下仅为本机找到的候选原文。",
    "done": "已核对本次选取的原文。",
}
NOTES = {
    "empty": "这些原文里没有找到能回答问题的依据。",
    "evidence": "找到了对应的原文，可以逐条回看。",
    "conflict": "原文给出了不同说法，请对照以下记录。",
    "partial": "只找到部分依据。请先看相关原文，缺少的信息暂时无法确认。",
}


def digest(*parts):
    return sha256(json.dumps(parts, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def _anchor(db, owner, ask, answer):
    scope = []
    if ask.project_id:
        project = owned(db, Project, owner, ask.project_id)
        scope = [
            project.version,
            *db.scalars(
                select(ProjectLink.id)
                .filter_by(owner_id=owner, project_id=project.id)
                .where(ProjectLink.entry_id.in_([item.id for item in answer.items]))
                .order_by(ProjectLink.id)
            ),
        ]
    prefs = model_choices.choice_stamp(db, owner, "retrieval", "rerank")
    if prefs:
        scope = [*scope, prefs]
    return digest(
        "ask.review.v1",
        owner,
        ask.q,
        ask.project_id,
        scope,
        ask_signal.SYSTEM,
        answer.truncated,
        [x.model_dump() for x in answer.items],
    )


def eligible(state, binding):
    return bool(binding and state.ask_selector is not None and binding in state.ask_allowlist)


def permits_review(db, owner, state):
    # An existing allowlist is still mandatory. A "local" choice bars a remote review,
    # and changing the preference invalidates every still-pending preview.
    current = model_choices.view(db, owner, state, state.config.read().public, "rerank", False)
    return not current.needs_confirmation and current.selected in ("off", "deepseek")


def validate(db, owner, preview):
    for item in preview.answer.items:
        library_ask._resolve(db, owner, item)
    if preview.anchor != _anchor(db, owner, preview, preview.answer):
        raise conflict()
    if preview.binding:
        try:
            if (
                ask_signal.binding(preview.q, tuple(x.quote for x in preview.answer.items))
                != preview.binding
            ):
                raise conflict()
        except ValueError:
            raise conflict() from None


def preview(state, owner, ask: Ask):
    with state.db() as db:
        db.connection().exec_driver_sql("BEGIN")
        base = library_ask._answer(db, owner, ask)
        page = ask_candidates.expand(db, owner, ask, base)
        anchor = _anchor(db, owner, ask, page)
    body = binding = None
    if page.items:
        quotes = tuple(x.quote for x in page.items)
        try:
            body = ask_signal.payload(ask.q, quotes)
            binding = ask_signal.binding(ask.q, quotes)
        except ValueError:
            page.message = "这些内容只能在本机查看，没有发给模型。"
    result = spec.AskReviewPreview(
        q=ask.q,
        project_id=ask.project_id,
        answer=page,
        instructions=ask_signal.SYSTEM,
        payload=body,
        binding=binding,
        anchor=anchor,
        eligible=eligible(state, binding),
    )
    with state.db() as db:
        db.connection().exec_driver_sql("BEGIN")
        validate(db, owner, result)
        if not permits_review(db, owner, state):
            result.eligible = False
        if result.eligible and db.scalar(
            select(AskReview.id).filter_by(owner_id=owner, binding=binding)
        ):
            result.eligible = False
    return result


def _stamp(row):
    return digest(
        "ask.job.v1",
        row.owner_id,
        row.request_id,
        row.instance,
        row.anchor,
        row.binding,
        row.status,
        row.decision,
        row.indices,
    )


def save(row, status, decision="", ids=()):
    row.status = status
    row.decision = decision
    row.indices = "".join(str(i) for i in ids)
    row.fingerprint = _stamp(row)


def find(db, owner, key):
    row = db.scalar(select(AskReview).filter_by(owner_id=owner, request_id=key))
    if row and row.fingerprint != _stamp(row):
        raise conflict()
    return row


def reserve(db, owner, key, instance, anchor, binding):
    if db.scalar(
        select(AskReview.id).where(
            AskReview.owner_id == owner, (AskReview.anchor == anchor) | (AskReview.binding == binding)
        )
    ):
        raise conflict()
    row = AskReview(owner_id=owner, request_id=key, instance=instance, anchor=anchor, binding=binding)
    save(row, "pending")
    db.add(row)
    db.flush()
    return row


def view(row, instance, plan=None):
    if row.status == "pending" and row.instance != instance:
        save(row, "unavailable")
    answer = None
    if plan:
        if plan.anchor != row.anchor:
            raise conflict()
        if row.status == "unavailable":
            answer = plan.answer
        if row.status == "done":
            page = plan.answer
            indices = [int(i) for i in row.indices]
            decision = ask_signal.parse(
                json.dumps(dict(status=row.decision, ids=indices)), len(page.items)
            )
            status = decision["status"]
            if page.truncated and status == "evidence":
                status = "partial"
            answer = Answer(
                status=status,
                message=NOTES[status],
                queries=page.queries,
                truncated=page.truncated,
                items=[page.items[i - 1] for i in decision["ids"]],
            )
    return spec.AskReviewResult(
        request_id=row.request_id, status=row.status, message=MESSAGES[row.status], answer=answer
    )


@dataclass(frozen=True)
class Task:
    owner: str
    key: str
    claim: str
    plan: spec.AskReviewPreview


def fail(state, task):
    with writing(state.db) as db:
        row = find(db, task.owner, task.key)
        if row and row.id == task.claim and row.status == "pending":
            save(row, "unavailable")


def run(state, task, token, selector):
    def current(db):
        cfg = state.config.read()
        if sessions.active_owner(db, token, cfg.invite) != task.owner:
            raise conflict()
        row = find(db, task.owner, task.key)
        if (
            not row
            or row.id != task.claim
            or row.status != "pending"
            or row.instance != state.ask_instance
            or row.anchor != task.plan.anchor
            or not eligible(state, task.plan.binding)
            or not permits_review(db, task.owner, state)
            or state.ask_selector is not selector
        ):
            raise conflict()
        with protect_credentials(cfg):
            validate(db, task.owner, task.plan)
        return row

    def fresh():
        # Serialize the final authority check with cancellation, withdrawal and logout.
        # Never hold the write reservation while waiting for the provider.
        with writing(state.db) as db:
            current(db)

    try:
        with accounts.guard_dispatch(fresh):
            raw = selector(ask_signal.SYSTEM, task.plan.payload)
        choice = ask_signal.parse(raw, len(task.plan.answer.items))
        with writing(state.db) as db:
            save(current(db), "done", choice["status"], choice["ids"])
    except Exception:
        fail(state, task)
    finally:
        state.ask_capacity.release()
