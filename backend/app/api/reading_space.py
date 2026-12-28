"""Local reader only. The separate phone router exposes none of these writes."""

from contextlib import contextmanager
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from app.api.library import protect
from app.api.reading import Offset, reader_write
from app.api.routes import Owner, browser_cookie
from app.core.errors import AppError
from app.repositories import sessions
from app.schemas import reading_space as spec
from app.schemas.contracts import ErrorBody
from app.schemas.library import Decision
from app.services import reading_space as service
from app.services import voice
from app.services.phones import snapshot
from app.tools.documents import protect_credentials

router = APIRouter(
    prefix="/api/v1/reading/space",
    dependencies=[Depends(protect)],
    responses={n: {"model": ErrorBody} for n in (400, 401, 403, 404, 409, 413, 415, 422, 500)},
)
Limit = Annotated[int, Query(ge=1, le=50)]


@contextmanager
def _write(request, owner):
    with reader_write(request) as db:
        cfg = request.app.state.config.read()
        if sessions.active_owner(db, request.cookies.get(browser_cookie(request)), cfg.invite) != owner:
            raise AppError("login_required", "请重新登录。", 401)
        yield db


def _read(request, owner, get):
    state = request.app.state
    with protect_credentials(state.config.read()), snapshot(state.db) as db:
        result = get(db)
    with snapshot(state.db) as db:
        cfg = state.config.read()
        if sessions.active_owner(db, request.cookies.get(browser_cookie(request)), cfg.invite) != owner:
            raise AppError("login_required", "请重新登录。", 401)
        with protect_credentials(cfg):
            if result != get(db):
                raise AppError("reading_changed", "阅读内容已变化，请刷新后再看。", 409)
    return result


@router.get("/settings")
def settings(request: Request, owner: Owner) -> spec.Settings:
    return _read(request, owner, lambda db: service.settings(service.state(db, owner)))


@router.post("/settings/preview")
def preview(request: Request, owner: Owner, data: spec.ReadingPreviewRequest) -> spec.Settings:
    return _read(
        request, owner, lambda db: service.settings(service.state(db, owner), data.preferences)
    )


@router.put("/settings")
def save(request: Request, owner: Owner, data: spec.SaveSettings) -> spec.Settings:
    with _write(request, owner) as db:
        return service.save(db, owner, data, data.preferences)


@router.post("/settings/reset")
def reset(request: Request, owner: Owner, data: Decision) -> spec.Settings:
    with _write(request, owner) as db:
        return service.save(db, owner, data, spec.ReadingPreferences())


@router.get("/sessions")
def sessions_page(
    request: Request, owner: Owner, offset: Offset = 0, limit: Limit = 12
) -> spec.ReadingHistory:
    return _read(request, owner, lambda db: service.history(db, owner, offset, limit))


@router.get("/sessions/current")
def current(request: Request, owner: Owner, offset: Offset = 0, limit: Limit = 20) -> spec.Current:
    return _read(request, owner, lambda db: service.current(db, owner, offset, limit))


@router.post("/sessions/open")
def switch(request: Request, owner: Owner, data: spec.ReadingSwitch) -> spec.Current:
    with _write(request, owner) as db:
        return service.switch(db, owner, data)


@router.post("/sessions/input")
def enter(request: Request, owner: Owner, data: spec.Question) -> spec.Current:
    with _write(request, owner) as db:
        return service.ask(db, owner, data)


@router.get("/permissions")
def permissions(request: Request, owner: Owner) -> spec.Permissions:
    state = request.app.state
    return _read(
        request,
        owner,
        lambda db: service.permissions(
            db,
            owner,
            state.config.read().public,
            state.endpoint,
            recording=not state.demonstration and voice.allowed(state.config, owner),
        ),
    )


@router.get("/sessions/topics")
def session_topics(
    request: Request, owner: Owner, offset: Offset = 0, limit: Limit = 12
) -> spec.ReadingSessionTopics:
    return _read(request, owner, lambda db: service.topics(db, owner, offset, limit))
