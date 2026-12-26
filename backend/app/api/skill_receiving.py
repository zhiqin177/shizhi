"""Owner confirmation surface. No mailbox installation, acknowledgment or offer via HTTP."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from app.api.library import protect
from app.api.reading import reader_write
from app.api.routes import JobID, Owner
from app.schemas import skill_receiving as spec
from app.schemas.contracts import ErrorBody
from app.schemas.library import Deleted, Identifier
from app.services import skill_receiving as receiving

router = APIRouter(
    prefix="/api/v1/skill-tasks/{key}/delivery",
    dependencies=[Depends(protect)],
    responses={
        n: {"model": ErrorBody} for n in (400, 401, 403, 404, 409, 413, 415, 422, 429, 500, 503)
    },
)


@router.get("")
def preview(key: JobID, request: Request, owner: Owner) -> spec.Delivery:
    with reader_write(request) as db:
        return receiving.preview(db, request.app.state, owner, key)


@router.post("")
def confirm(key: JobID, request: Request, owner: Owner, data: spec.Dispatch) -> spec.Delivery:
    with reader_write(request) as db:
        return receiving.confirm(db, request.app.state, owner, key, data)


@router.get("/incoming")
def pending(
    key: JobID, request: Request, owner: Owner, offset: Annotated[int, Query(ge=0, le=1000000)] = 0
) -> list[Identifier]:
    with reader_write(request) as db:
        return receiving.pending(db, request.app.state, owner, key, offset)


@router.get("/incoming/{slot}")
def inspect(key: JobID, slot: JobID, request: Request, owner: Owner) -> spec.Fragment:
    with reader_write(request) as db:
        return receiving.inspect(db, request.app.state, owner, key, slot)


@router.post("/incoming/{slot}")
def release(
    key: JobID, slot: JobID, request: Request, owner: Owner, data: spec.Release
) -> spec.Released:
    with reader_write(request) as db:
        return receiving.release(db, request.app.state, owner, key, slot, data)


@router.delete("/incoming/{slot}")
def discard(key: JobID, slot: JobID, request: Request, owner: Owner, data: spec.Release) -> Deleted:
    with reader_write(request) as db:
        receiving.discard(db, request.app.state, owner, key, slot, data)
    return Deleted()
