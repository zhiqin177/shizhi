"""Voice input preference and explicit dictation are desktop-only actions."""

from fastapi import APIRouter, Depends, Request

from app.api.library import protect
from app.api.qwen_voice import binding
from app.api.routes import Owner
from app.api.voice import local
from app.schemas import api_check as probe
from app.schemas import voice_input as q
from app.schemas.contracts import ErrorBody
from app.services import api_check, voice_input

router = APIRouter(
    prefix="/api/v1",
    dependencies=[Depends(protect), Depends(local)],
    responses={n: {"model": ErrorBody} for n in (400, 401, 403, 409, 413, 415, 422, 429, 500, 503)},
)


@router.post("/settings/api/check")
def check_api(
    request: Request, owner: Owner, data: probe.CompatibleTrial | probe.QwenTrial
) -> probe.Checked:
    state, cookie, _ = binding(request, owner)
    return api_check.run(state, owner, cookie, data)


@router.get("/settings/voice/input")
def status(request: Request, owner: Owner) -> q.VoiceInput:
    return voice_input.status(request.app.state, owner)


@router.put("/settings/voice/input")
def choose(request: Request, owner: Owner, data: q.VoiceInputChange) -> q.VoiceInput:
    state, cookie, _ = binding(request, owner)
    return voice_input.change(state, owner, cookie, data)


@router.post("/reading/voice/input")
def dictate(request: Request, owner: Owner, data: q.Dictation) -> q.Dictated:
    state, cookie, _ = binding(request, owner)
    return voice_input.dictate(state, owner, cookie, data)
