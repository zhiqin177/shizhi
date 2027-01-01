"""Only the authenticated, same-origin desktop may prepare or submit a turn."""

from fastapi import APIRouter, Depends, Request

from app.api.library import protect
from app.api.qwen_voice import binding
from app.api.routes import Owner, browser_cookie
from app.api.voice import local
from app.repositories.owned import snapshot
from app.schemas import composer as q
from app.schemas.contracts import ErrorBody
from app.services import companion_model, composer, composer_catalog, composer_files
from app.services.composer_once import reserve
from app.tools.documents import protect_credentials

router = APIRouter(
    prefix="/api/v1/reading/companion/input",
    dependencies=[Depends(protect), Depends(local)],
    responses={
        n: {"model": ErrorBody} for n in (400, 401, 403, 404, 409, 413, 415, 422, 429, 500, 503)
    },
)


@router.get("")
def options(request: Request, owner: Owner) -> q.ComposerOptions:
    state = request.app.state
    with snapshot(state.db) as db, protect_credentials(state.config.read()):
        return composer_catalog.catalog(state, db, owner)


@router.get("/pins")
def pins(request: Request, owner: Owner) -> q.ComposerSources:
    state = request.app.state
    with snapshot(state.db) as db, protect_credentials(state.config.read()):
        return composer_catalog.sources(db, owner, "pins")


@router.get("/projects")
def projects(request: Request, owner: Owner) -> q.ComposerSources:
    state = request.app.state
    with snapshot(state.db) as db, protect_credentials(state.config.read()):
        return composer_catalog.sources(db, owner, "projects")


def _session(state, owner, cookie):
    with snapshot(state.db) as db:
        return companion_model._session(db, owner, cookie, state.config.read())


@router.post("/file")
def attach(request: Request, owner: Owner, data: q.ComposerUpload) -> q.ComposerFile:
    state, cookie, _ = binding(request, owner)
    with reserve(state.composer_upload), protect_credentials(state.config.read()):
        name, text = composer_files.extract(data)
        return state.composer_files.add(_session(state, owner, cookie), name, text)


@router.post("/remove")
def remove(request: Request, owner: Owner, data: q.ComposerRemove) -> q.ComposerReleased:
    state, cookie, _ = binding(request, owner)
    state.composer_files.remove(_session(state, owner, cookie), data.id)
    return q.ComposerReleased()


@router.post("/preview")
def preview(request: Request, owner: Owner, data: q.ComposerDraft) -> q.ComposerPreview:
    state = request.app.state
    with snapshot(state.db) as db:
        return composer.plan(state, db, owner, request.cookies.get(browser_cookie(request)), data)


@router.post("/send")
def send(request: Request, owner: Owner, data: q.ComposerSend) -> q.ComposerResponse:
    state, cookie, _ = binding(request, owner)
    return composer.send(state, owner, cookie, data)
