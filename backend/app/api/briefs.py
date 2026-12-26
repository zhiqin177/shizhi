"""These routes are mounted only on the loopback administration application."""

from typing import Annotated

from fastapi import APIRouter, Query, Request, Response

from app.api.routes import JobID, Owner
from app.schemas.briefs import (
    Approval,
    CancelGrant,
    GrantInfo,
    GrantRequest,
    PhoneInfo,
    Phones,
    Reading,
)
from app.schemas.contracts import ErrorBody
from app.schemas.library import Consent, Deleted
from app.services import briefs, phones
from app.tools.documents import protect_credentials

router = APIRouter(
    prefix="/api/v1",
    responses={
        code: {"model": ErrorBody} for code in (401, 403, 404, 409, 413, 415, 422, 429, 500, 503)
    },
)
Stamp = Annotated[int | None, Query(ge=1, le=253402300799999)]


@router.get("/briefs")
def get_briefs(
    request: Request,
    owner: Owner,
    cutoff: Stamp = None,
    before: Stamp = None,
    offset: Annotated[int, Query(ge=0, le=10000000)] = 0,
    news_offset: Annotated[int, Query(ge=0, le=10000000)] = 0,
) -> Reading:
    state = request.app.state
    with phones.snapshot(state.db) as db:
        return briefs.reading(
            db,
            owner,
            cutoff=cutoff,
            before=before,
            offset=offset,
            news_offset=news_offset,
            now=state.scheduler.clock(),
            local_review=True,
        )


@router.get("/phones")
def list_devices(request: Request, owner: Owner) -> Phones:
    state = request.app.state
    with phones.snapshot(state.db) as db:
        return phones.devices(db, owner, state.endpoint)


@router.post("/phones/code")
def issue(request: Request, owner: Owner, data: GrantRequest) -> GrantInfo:
    state = request.app.state
    with protect_credentials(state.config.read()):
        return phones.issue_code(state.db, owner, state.endpoint, data)


@router.get("/phones/qr/{key}.png", response_class=Response)
def image(request: Request, owner: Owner, key: JobID) -> Response:
    state = request.app.state
    with phones.snapshot(state.db) as db:
        return Response(phones.qr(db, owner, state.endpoint, key), media_type="image/png")


@router.delete("/phones/code")
def cancel(request: Request, owner: Owner, data: CancelGrant) -> Deleted:
    phones.cancel(request.app.state.db, owner, data.grant_id)
    return Deleted()


@router.post("/phones/confirm")
def approve(request: Request, owner: Owner, data: Approval) -> PhoneInfo:
    state = request.app.state
    return phones.approve(state.db, owner, state.endpoint, data)


@router.delete("/phones/{key}")
def revoke(request: Request, owner: Owner, key: JobID, data: Consent) -> PhoneInfo:
    return phones.revoke(request.app.state.db, owner, key)
