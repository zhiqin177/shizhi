"""Read the same scoped list on return. No device grant, generator, or write access."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.api.library import FreshReader, _check_reader, protect
from app.api.routes import Owner
from app.schemas import reading_feed as spec
from app.schemas.contracts import ErrorBody
from app.services import reading_feed
from app.services.phones import snapshot

router = APIRouter(
    prefix="/api/v1/reading/feed",
    dependencies=[Depends(protect)],
    responses={n: {"model": ErrorBody} for n in (400, 401, 403, 404, 409, 413, 415, 422, 500, 503)},
)


def _read(data, request, owner, action):
    state = request.app.state
    with snapshot(state.db) as db:
        return owner, action(db, owner, data, state.scheduler.clock())


def _page(data: spec.Listing, request: Request, owner: Owner):
    return _read(data, request, owner, reading_feed.page)


def _detail(data: spec.Open, request: Request, owner: Owner):
    return _read(data, request, owner, reading_feed.detail)


def _days(data: spec.Days, request: Request, owner: Owner):
    return _read(data, request, owner, reading_feed.days)


@router.post("")
def listing(
    result: Annotated[tuple[str, spec.FeedPage], Depends(_page)], reader: FreshReader
) -> spec.FeedPage:
    _check_reader(result[0], reader)
    return result[1]


@router.post("/detail")
def detail(
    result: Annotated[tuple[str, spec.FeedDetail], Depends(_detail)], reader: FreshReader
) -> spec.FeedDetail:
    _check_reader(result[0], reader)
    return result[1]


@router.post("/days")
def days(
    result: Annotated[tuple[str, spec.Calendar], Depends(_days)], reader: FreshReader
) -> spec.Calendar:
    _check_reader(result[0], reader)
    return result[1]
