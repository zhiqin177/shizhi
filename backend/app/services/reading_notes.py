"""A note never owns its source or caches its text."""

from sqlalchemy import select

from app.core.errors import AppError
from app.models.reading_notes import ReadingNote
from app.repositories.owned import owned
from app.schemas.reading_notes import MAX_THOUGHT, ReadingNoteCard, ReadingNoteDetail
from app.services import reading
from app.tools.documents import private_text


def _validate(value: str) -> None:
    if (
        not isinstance(value, str)
        or len(value) > MAX_THOUGHT
        or private_text(value)
        or any("\x80" <= c <= "\x9f" or "\ud800" <= c <= "\udfff" for c in value)
    ):
        raise AppError("unsafe_content", "想法含敏感信息或不支持的字符，请核对。", 422)


def card(row):
    return ReadingNoteCard(
        id=row.id, version=row.version, created_at=row.created_at, updated_at=row.updated_at
    )


def listing(db, owner, offset, limit):
    query = (
        select(ReadingNote.id, ReadingNote.version, ReadingNote.created_at, ReadingNote.updated_at)
        .where(ReadingNote.owner_id == owner)
        .order_by(ReadingNote.created_at.desc(), ReadingNote.id.desc())
        .offset(offset)
        .limit(limit)
    )
    return [card(row) for row in db.execute(query)]


def create(db, owner, data):
    _validate(data.thought)
    reading.current(db, owner, data.pin_id, data.pin_version)
    row = ReadingNote(
        owner_id=owner, pin_id=data.pin_id, pin_version=data.pin_version, thought=data.thought
    )
    db.add(row)
    db.flush()
    return card(row)


def detail(db, owner, key, version, context):
    row = owned(db, ReadingNote, owner, key, version)
    _validate(row.thought)
    result = dict(**card(row).model_dump(), thought=row.thought)
    if row.pin_id is None:
        return ReadingNoteDetail(
            **result, status="removed", message="原选区或资料已移除，想法仍保留。", pin=None
        )
    try:
        current = reading.current(db, owner, row.pin_id, row.pin_version)
        pin = reading.view(db, current, context)
    except AppError as exc:
        if exc.status not in (404, 409, 422):
            raise
        return ReadingNoteDetail(
            **result, status="unavailable", message="原选区已变化或暂时无法核对，想法仍保留。", pin=None
        )
    return ReadingNoteDetail(**result, status="available", message="已核对原选区。", pin=pin)


def edit(db, owner, key, data):
    row = owned(db, ReadingNote, owner, key, data.version)
    _validate(data.thought)
    if row.thought != data.thought:
        row.thought = data.thought
        row.touch()
    return card(row)


def remove(db, owner, key, version):
    db.delete(owned(db, ReadingNote, owner, key, version))
