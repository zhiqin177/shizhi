"""Local note management. A phone grant does not authorize access to private thoughts."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from app.api.library import FreshReader, protect
from app.api.reading import Context, Offset, Version, reader_write
from app.api.routes import JobID, Owner
from app.core.errors import AppError, conflict
from app.schemas import reading_notes as spec
from app.schemas.contracts import ErrorBody
from app.schemas.library import Decision, Deleted
from app.services import reading_notes as notes
from app.services.phones import snapshot
from app.tools.documents import protect_credentials

router = APIRouter(
    prefix="/api/v1/reading/notes",
    dependencies=[Depends(protect)],
    responses={
        status: {"model": ErrorBody}
        for status in (400, 401, 403, 404, 409, 413, 415, 422, 429, 500, 503)
    },
)


@router.post("", status_code=201)
def save_note(data: spec.ReadingNoteCreate, request: Request, owner: Owner) -> spec.ReadingNoteCard:
    with reader_write(request) as db:
        return notes.create(db, owner, data)


def _page(
    request: Request, owner: Owner, offset: Offset = 0, limit: Annotated[int, Query(ge=1, le=100)] = 25
):
    with snapshot(request.app.state.db) as db:
        return owner, notes.listing(db, owner, offset, limit), offset, limit


def _same(owner, reader):
    if owner != reader:
        raise AppError("login_required", "请重新登录。", 401)


@router.get("")
def list_notes(
    request: Request, item: Annotated[tuple, Depends(_page)], reader: FreshReader
) -> list[spec.ReadingNoteCard]:
    owner, rows, offset, limit = item
    _same(owner, reader)
    with snapshot(request.app.state.db) as db:
        if notes.listing(db, owner, offset, limit) != rows:
            raise conflict()
    return rows


def _detail(request: Request, owner: Owner, key: JobID, version: Version, context: Context = 0):
    with snapshot(request.app.state.db) as db:
        return owner, notes.detail(db, owner, key, version, context), context


@router.get("/{key}")
def open_note(
    request: Request, item: Annotated[tuple, Depends(_detail)], reader: FreshReader
) -> spec.ReadingNoteDetail:
    owner, previous, context = item
    _same(owner, reader)
    with snapshot(request.app.state.db) as db, protect_credentials(request.app.state.config.read()):
        if notes.detail(db, owner, previous.id, previous.version, context) != previous:
            raise conflict()
    return previous


@router.put("/{key}")
def change_note(
    key: JobID, data: spec.ReadingNoteEdit, request: Request, owner: Owner
) -> spec.ReadingNoteCard:
    with reader_write(request) as db:
        return notes.edit(db, owner, key, data)


@router.delete("/{key}")
def remove_note(key: JobID, data: Decision, request: Request, owner: Owner) -> Deleted:
    with reader_write(request) as db:
        notes.remove(db, owner, key, data.version)
    return Deleted()
