"""Authenticated local desktop only. No device or demonstration access."""

from fastapi import APIRouter, Depends, Request

from app.api.library import protect
from app.api.routes import Owner, browser_cookie, logged_in
from app.api.voice import local
from app.core.errors import conflict
from app.repositories import sessions
from app.schemas import qwen_voice as q
from app.schemas.contracts import ErrorBody
from app.services.qwen_voice import output_status, setting

router = APIRouter(
    prefix="/api/v1",
    dependencies=[Depends(protect), Depends(local)],
    responses={n: {"model": ErrorBody} for n in (400, 401, 403, 409, 413, 415, 422, 429, 500, 503)},
)


def binding(request, owner):
    if logged_in(request) != owner:
        raise conflict()
    state = request.app.state
    cookie = request.cookies[browser_cookie(request)]
    return state, cookie, sessions.digest(cookie, state.config.read().invite)


@router.get("/settings/voice/output")
def read_output(request: Request, owner: Owner) -> q.VoiceOutput:
    state, _, _ = binding(request, owner)
    return output_status(state, owner)


@router.get("/settings/voice/qwen")
def status(request: Request, owner: Owner) -> q.QwenSetting:
    return setting(request.app.state.config.read())


@router.put("/settings/voice/qwen")
def configure(request: Request, owner: Owner, data: q.QwenChange) -> q.QwenSetting:
    state, _, _ = binding(request, owner)
    return setting(
        state.config.set_qwen(data.revision, data.enabled, data.key.get_secret_value(), data.clear)
    )


@router.post("/reading/voice/qwen/preview")
def preview(request: Request, owner: Owner, data: q.QwenPreview) -> q.QwenOffer:
    state, _, session = binding(request, owner)
    return state.qwen_turns.preview(state, owner, session, data)


@router.post("/reading/voice/qwen/confirm")
def confirm(request: Request, owner: Owner, data: q.QwenAccept) -> q.QwenOutput:
    state, cookie, session = binding(request, owner)
    return state.qwen_turns.execute(state, owner, cookie, session, data)


@router.post("/reading/voice/qwen/cancel")
def cancel(request: Request, owner: Owner, data: q.QwenTicket) -> q.QwenCancelled:
    state, _, session = binding(request, owner)
    state.qwen_turns.drop(data.id, session)
    return q.QwenCancelled()
