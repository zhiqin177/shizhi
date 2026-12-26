"""Translate exactly one confirmed pin. Re-check the pin before sending and publishing."""

import json
from contextlib import contextmanager
from dataclasses import dataclass

from sqlalchemy import select

from app.core.errors import AppError, conflict
from app.models.reading import Translation
from app.repositories import sessions
from app.repositories.owned import writing
from app.schemas import reading as spec
from app.services import companion, reading
from app.services import translation_text as text
from app.services.reading_spans import select_span
from app.tools import accounts
from app.tools.documents import protect_credentials

_MESSAGES = {
    "pending": "正在翻译，可以先读原文。",
    "done": "按原句顺序对照译文。",
    "unavailable": "这次没能完成翻译，原文仍可阅读。",
    "cancelled": "已取消，保留原文。",
}


def source(db, owner, key, version):
    pin, bound, body, _, _ = reading.current(db, owner, key, version)
    span = select_span(body, *bound.selection)
    try:
        sentences = text.split(span["quote"])
        digest = text.binding(sentences)
    except ValueError:
        raise AppError("invalid_english", "请选择同一段内的一至三句英文正文或文字图注。", 422) from None
    return spec.TranslationBase(
        pin_id=pin.id, version=version, source=span, sentences=list(sentences), binding=digest
    ), pin.fingerprint


def eligible(state, digest):
    return state.translation_selector is not None and digest in state.translation_allowlist


def _stamp(row, anchor):
    return companion._hash(
        "reading.translation.v1",
        anchor,
        row.owner_id,
        row.pin_id,
        row.pin_version,
        row.request_id,
        row.instance,
        row.binding,
        row.status,
        row.result,
    )


def _set(row, anchor, status, result=None):
    row.status, row.result = status, result
    row.fingerprint = _stamp(row, anchor)


def lookup(db, owner, src, anchor, request_id):
    row = db.scalar(
        select(Translation).where(Translation.owner_id == owner, Translation.request_id == request_id)
    )
    if row and (
        row.pin_id != src.pin_id
        or row.pin_version != src.version
        or row.binding != src.binding
        or row.fingerprint != _stamp(row, anchor)
        or row.status not in _MESSAGES
        or (row.status == "done") != (row.result is not None)
    ):
        raise conflict()
    return row


def reserve(db, owner, src, anchor, request_id, instance):
    if db.scalar(
        select(Translation.id).where(
            Translation.pin_id == src.pin_id, Translation.pin_version == src.version
        )
    ):
        raise conflict()
    row = Translation(
        owner_id=owner,
        pin_id=src.pin_id,
        pin_version=src.version,
        request_id=request_id,
        binding=src.binding,
        instance=instance,
    )
    _set(row, anchor, "pending")
    db.add(row)
    db.flush()
    return row


def view(row, src, anchor, instance, *, cancel=False):
    if row is None:
        raise AppError("not_found", "找不到这次翻译。", 404)
    if cancel:
        _set(row, anchor, "cancelled")
    elif row.status == "pending" and instance != row.instance:
        # A previous process may have sent this request. Never retry it.
        _set(row, anchor, "unavailable")
    try:
        lines = text.parse(row.result, tuple(src.sentences)) if row.status == "done" else ()
    except ValueError:
        raise conflict() from None
    return spec.TranslationView(
        **src.model_dump(),
        request_id=row.request_id,
        status=row.status,
        message=_MESSAGES[row.status],
        translations=list(lines),
    )


@dataclass(frozen=True)
class Task:
    owner: str
    pin: str
    version: int
    request_id: str
    claim_id: str
    anchor: str


def fail(state, task):
    # This operation only removes the pending status, never attaches output.
    with writing(state.db) as db:
        row = db.get(Translation, task.claim_id)
        if (
            row
            and row.owner_id == task.owner
            and row.request_id == task.request_id
            and row.status == "pending"
            and row.fingerprint == _stamp(row, task.anchor)
        ):
            _set(row, task.anchor, "unavailable")


def run(state, task, token, selector):
    @contextmanager
    def current():
        with writing(state.db) as db:
            cfg = state.config.read()
            if sessions.active_owner(db, token, cfg.invite) != task.owner:
                raise conflict()
            with protect_credentials(cfg):
                src, anchor = source(db, task.owner, task.pin, task.version)
                row = lookup(db, task.owner, src, anchor, task.request_id)
                if (
                    row is None
                    or row.id != task.claim_id
                    or row.status != "pending"
                    or row.instance != state.translation_instance
                    or anchor != task.anchor
                    or not eligible(state, src.binding)
                    or state.translation_selector is not selector
                ):
                    raise conflict()
                yield src, row

    def fresh():
        with current():
            pass

    try:
        with current() as (src, _):
            body = text.payload(tuple(src.sentences))
        # Both account check and dispatch repeat this guard in the transport thread.
        with accounts.guard_dispatch(fresh):
            raw = selector(text.SYSTEM, body)
        with current() as (src, row):
            lines = text.parse(raw, tuple(src.sentences))
            result = json.dumps({"translations": lines}, ensure_ascii=False, separators=(",", ":"))
            _set(row, task.anchor, "done", result)
    except Exception:
        fail(state, task)
    finally:
        state.translation_capacity.release()
