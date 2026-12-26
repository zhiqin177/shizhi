"""A submitted question resolves its original pin, regardless of later navigation."""

import hashlib
import json
from dataclasses import dataclass

from sqlalchemy import select

from app.core.errors import AppError, conflict
from app.models.companion import Dialogue, ReadingPlace, ReadingTurn
from app.models.library import uid
from app.repositories.owned import owned
from app.schemas import companion as spec
from app.services import companion_passages, provenance, reading
from app.services.reading_spans import select_span
from app.tools.documents import private_text

_MESSAGES = {
    "selected": "所选原话。仅回读原文，未推断答案。",
    "excerpt": "找到相关原句。请结合出处与限定条件阅读。",
    "source": "列出支持当前正文的出处。",
    "clarify": "范围不够明确，请重新选择一句话或补充问题。",
    "no_evidence": "在指定范围内未找到足够依据。可以选中另一段或改查本文。",
}


def _safe(text):
    if private_text(text) or any("\x80" <= c <= "\x9f" or "\ud800" <= c <= "\udfff" for c in text):
        raise AppError("unsafe_content", "内容含敏感信息或不支持的字符，请核对。", 422)


def _hash(*parts):
    return hashlib.sha256(
        json.dumps(parts, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()


def _place(row):
    return spec.Place(
        id=row.id,
        version=row.version,
        entry_id=row.entry_id,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _card(row):
    return spec.DialogueCard(
        id=row.id,
        version=row.version,
        created_at=row.created_at,
        updated_at=row.updated_at,
        turn_count=row.turn_count,
        has_draft=bool(row.draft.strip()),
    )


def page(db, owner, model, offset, limit):
    formatter = _place if model is ReadingPlace else _card
    stmt = (
        select(model)
        .where(model.owner_id == owner)
        .order_by(model.updated_at.desc(), model.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return [formatter(row) for row in db.scalars(stmt)]


def remember(db, owner, entry_id, data):
    pin = reading.current(db, owner, data.pin_id, data.pin_version)[0]
    if pin.entry_id != entry_id:
        raise conflict()
    row = db.scalar(
        select(ReadingPlace).where(ReadingPlace.owner_id == owner, ReadingPlace.entry_id == entry_id)
    )
    if not row:
        if data.previous_id is not None:
            raise conflict()
        row = ReadingPlace(owner_id=owner, entry_id=entry_id, pin_id=pin.id, pin_version=pin.version)
        db.add(row)
        db.flush()
    else:
        if (row.id, row.version) != (data.previous_id, data.previous_version):
            raise conflict()
        if row.pin_id != pin.id or row.pin_version != pin.version:
            row.pin_id, row.pin_version = pin.id, pin.version
            row.touch()
    return _place(row)


def resume(db, owner, key, version, context):
    row = owned(db, ReadingPlace, owner, key, version)
    active = reading.current(db, owner, row.pin_id, row.pin_version)
    if active[0].entry_id != row.entry_id:
        raise conflict()
    return spec.Resume(**_place(row).model_dump(), pin=reading.view(db, active, context))


def begin(db, owner, data):
    _safe(data.draft)
    if data.scope == "follow_up" or not data.draft.strip():
        raise AppError("invalid_start", "请先选择提问范围并开始输入。", 422)
    active = reading.current(db, owner, data.pin_id, data.pin_version)
    signature = _hash(data.pin_id, data.pin_version, active[0].fingerprint, data.draft, data.scope)
    row = db.scalar(
        select(Dialogue).where(Dialogue.owner_id == owner, Dialogue.request_id == data.request_id)
    )
    if row:
        if row.opening_digest != signature or row.pin_id != data.pin_id:
            raise conflict()
    else:
        row = Dialogue(
            owner_id=owner,
            pin_id=data.pin_id,
            pin_version=data.pin_version,
            scope=data.scope,
            draft=data.draft,
            request_id=data.request_id,
            opening_digest=signature,
        )
        db.add(row)
        db.flush()
    return _card(row)


def revise(db, owner, key, data):
    row = owned(db, Dialogue, owner, key, data.version)
    reading.current(db, owner, row.pin_id, row.pin_version)
    _safe(data.draft)
    if data.scope == "follow_up" and row.turn_count == 0:
        raise AppError("no_previous_turn", "还没有可继续追问的上文。", 422)
    if (row.draft, row.scope) != (data.draft, data.scope):
        row.scope, row.draft = data.scope, data.draft
        row.touch()
    return _card(row)


def _stamp(pin, turn):
    return _hash(
        "companion.v1",
        pin.fingerprint,
        turn.owner_id,
        turn.id,
        turn.number,
        turn.dialogue_id,
        turn.draft_version,
        turn.request_id,
        turn.scope,
        turn.question,
        turn.result,
        turn.start,
        turn.end,
    )


def _verified(pin, turn):
    if not turn or turn.fingerprint != _stamp(pin, turn):
        raise conflict()
    _safe(turn.question)
    return turn


def _fingerprint(row, active):
    return _hash(
        row.owner_id,
        row.id,
        row.version,
        row.turn_count,
        row.pin_id,
        row.pin_version,
        active[0].fingerprint,
        row.draft,
        row.scope,
    )


@dataclass(frozen=True)
class Pending:
    signature: str
    prior: str | None
    found: tuple[str, int | None, int | None]


def _replay(db, owner, key, data, active):
    turn = db.scalar(
        select(ReadingTurn).where(
            ReadingTurn.owner_id == owner, ReadingTurn.request_id == data.request_id
        )
    )
    if turn and (turn.dialogue_id != key or turn.draft_version != data.version):
        raise conflict()
    return _verified(active[0], turn) if turn else None


def _base(db, owner, key, data):
    row = owned(db, Dialogue, owner, key)
    active = reading.current(db, owner, row.pin_id, row.pin_version)
    old = _replay(db, owner, key, data, active)
    if old:
        return row, active, old, None
    if row.version != data.version:
        raise conflict()
    _safe(row.draft)
    if not row.draft.strip():
        raise AppError("empty_draft", "请先输入问题。", 422)
    prior = None
    if row.scope == "follow_up":
        last = db.scalar(
            select(ReadingTurn).where(
                ReadingTurn.owner_id == owner,
                ReadingTurn.dialogue_id == key,
                ReadingTurn.number == row.turn_count,
            )
        )
        prior = _verified(active[0], last)
    return row, active, None, prior


def prepare(db, owner, key, data):
    """Perform potentially expensive in-article search outside the SQLite write lock."""
    row, active, old, prior = _base(db, owner, key, data)
    if old:
        return None
    found = companion_passages.locate(db, owner, active, row.scope, row.draft, prior)
    return Pending(_fingerprint(row, active), prior.fingerprint if prior else None, found)


def submit(db, owner, key, data, pending):
    row, active, turn, prior = _base(db, owner, key, data)
    if not turn:
        if (
            not pending
            or pending.signature != _fingerprint(row, active)
            or pending.prior != (prior.fingerprint if prior else None)
        ):
            raise conflict()
        status, start, end = pending.found
        if start is not None:
            select_span(active[2], start, end)
        turn = ReadingTurn(
            owner_id=owner,
            id=uid(),
            dialogue_id=row.id,
            number=row.turn_count + 1,
            request_id=data.request_id,
            draft_version=row.version,
            question=row.draft,
            scope=row.scope,
            result=status,
            start=start,
            end=end,
        )
        turn.fingerprint = _stamp(active[0], turn)
        db.add(turn)
        row.turn_count += 1
        row.draft = ""
        row.touch()
    return spec.SentTurn(id=turn.id, number=turn.number, dialogue_version=turn.draft_version + 1)


def _answer(active, turn, sources):
    pin, _, body, kind, _ = active
    _verified(pin, turn)
    message = _MESSAGES[turn.result]
    if turn.result == "source" and kind == "manual":
        message = "正文为本人修订，不能将原始收取记录当作当前正文的出处。"
    return spec.Answer(
        id=turn.id,
        number=turn.number,
        question=turn.question,
        scope=turn.scope,
        status=turn.result,
        message=message,
        created_at=turn.created_at,
        citation=select_span(body, turn.start, turn.end) if turn.start is not None else None,
        sources=sources if turn.result == "source" and kind == "original" else [],
        origin_kind=kind,
    )


def detail(db, owner, key, version, offset, limit, context):
    row = owned(db, Dialogue, owner, key, version)
    _safe(row.draft)
    active = reading.current(db, owner, row.pin_id, row.pin_version)
    stmt = (
        select(ReadingTurn)
        .where(ReadingTurn.dialogue_id == key, ReadingTurn.owner_id == owner)
        .order_by(ReadingTurn.number.desc())
        .offset(offset)
        .limit(limit)
    )
    turns = list(db.scalars(stmt))
    if len(turns) != min(limit, max(0, row.turn_count - offset)):
        raise conflict()
    sources = []
    if any(turn.result == "source" for turn in turns):
        proof = provenance.evidence(db, owner, active[0].entry_id, version=active[4])
        sources = [item for item in proof.sources if item.relation == "supports"]
        for item in sources:
            _safe(item.locator)
    return spec.DialogueView(
        **_card(row).model_dump(),
        pin=reading.view(db, active, context),
        draft=row.draft,
        scope=row.scope,
        turns=[_answer(active, t, sources) for t in reversed(turns)],
        more=offset + limit < row.turn_count,
    )
