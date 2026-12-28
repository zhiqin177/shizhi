"""Versioned project summaries, complete stage history and reader positions."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.api import project_folder
from app.api.library import FreshReader, _check_reader, protect
from app.api.reading import reader_write
from app.api.routes import JobID, Owner
from app.core.errors import conflict
from app.models.reading_index import Visit
from app.repositories.owned import owned
from app.schemas import reading_index as spec
from app.schemas.contracts import ErrorBody
from app.schemas.library import Decision, Deleted
from app.services import projects as project_service
from app.services import reading_index as service
from app.services.phones import snapshot
from app.tools.documents import protect_credentials

router = APIRouter(
    prefix="/api/v1/reading",
    dependencies=[Depends(protect)],
    responses={n: {"model": ErrorBody} for n in (400, 401, 403, 404, 409, 413, 415, 422, 500, 503)},
)


def _read(request, owner, fn, *args):
    state = request.app.state
    with snapshot(state.db) as db:
        return owner, fn(db, owner, *args, state.scheduler.clock())


def _projects(request: Request, owner: Owner):
    return _read(request, owner, service.listing)


@router.get("/projects")
def projects(view: Annotated[tuple, Depends(_projects)], reader: FreshReader) -> spec.Portfolio:
    _check_reader(view[0], reader)
    return view[1]


def _timeline(request: Request, owner: Owner, key: JobID, data: spec.ReadingPage):
    return _read(request, owner, service.timeline, key, data)


@router.post("/projects/{key}/timeline")
def timeline(view: Annotated[tuple, Depends(_timeline)], reader: FreshReader) -> spec.ReadingTimeline:
    _check_reader(view[0], reader)
    return view[1]


@router.post("/projects/{key}/verify")
def verify(request: Request, owner: Owner, key: JobID, data: Decision) -> spec.ReadingTimeline:
    observation = project_folder.choose(request, owner, key, data.version)
    with reader_write(request) as db:
        project_service.verify_folder(db, owner, key, data.version, observation)
        return service.timeline(db, owner, key, spec.ReadingPage(), request.app.state.scheduler.clock())


@router.post("/projects/{key}/decision")
def decision(
    request: Request, owner: Owner, key: JobID, data: spec.ProjectDecision
) -> spec.ReadingTimeline:
    with reader_write(request) as db:
        return service.decide(db, owner, key, data, request.app.state.scheduler.clock())


@router.put("/projects/{key}/intro")
def intro(request: Request, owner: Owner, key: JobID, data: spec.Intro) -> spec.ReadingSummary:
    with reader_write(request) as db:
        return service.describe(db, owner, key, data, request.app.state.scheduler.clock())


@router.put("/history")
def record(request: Request, owner: Owner, data: spec.Mark) -> spec.Seen:
    with reader_write(request) as db:
        return service.mark(db, owner, data, request.app.state.scheduler.clock())


def _history(request: Request, owner: Owner, data: spec.ReadingPage):
    return _read(request, owner, service.history, data)


@router.post("/history")
def history(view: Annotated[tuple, Depends(_history)], reader: FreshReader) -> spec.Footprints:
    _check_reader(view[0], reader)
    return view[1]


@router.delete("/history/{key}")
def remove(request: Request, owner: Owner, key: JobID, data: Decision) -> Deleted:
    with reader_write(request) as db:
        db.delete(owned(db, Visit, owner, key, data.version))
    return Deleted()


def _location(request: Request, owner: Owner, data: spec.ReadingLocationQuery):
    return _read(request, owner, service.locate, data)


@router.post("/history/locate")
def locate(
    request: Request, view: Annotated[tuple, Depends(_location)], reader: FreshReader
) -> spec.ReadingLocation:
    owner, result = view
    _check_reader(owner, reader)
    query = spec.ReadingLocationQuery(key=result.key, source_version=result.source_version)
    with protect_credentials(request.app.state.config.read()):
        if result != _read(request, reader, service.locate, query)[1]:
            raise conflict()
    return result
