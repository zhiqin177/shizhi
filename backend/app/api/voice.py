"""Desktop only. Authentication, origin, grant and version are independent checks."""

from fastapi import APIRouter, Depends, Request

from app.api.library import protect
from app.api.routes import Owner, logged_in
from app.core.errors import AppError
from app.schemas.contracts import ErrorBody
from app.schemas.voice import Recording, SaveVoice, Transcript, VoiceReady, VoiceRequest, VoiceSetting
from app.services import voice
from app.tools.documents import protect_credentials


def local(request: Request) -> None:
    host = request.headers.get("host", "")
    if (
        request.app.state.demonstration
        or request.url.query
        or len(request.headers.getlist("host")) != 1
        or request.headers.get("sec-fetch-site", "same-origin") != "same-origin"
        or request.headers.getlist("origin") not in ([], ["http://" + host])
        or (request.method != "GET" and not request.headers.getlist("origin"))
    ):
        raise AppError("permission_denied", "请从本机正式阅读页操作。", 403)


router = APIRouter(
    prefix="/api/v1",
    dependencies=[Depends(protect), Depends(local)],
    responses={
        n: {"model": ErrorBody} for n in (400, 401, 403, 404, 409, 413, 415, 422, 429, 500, 503)
    },
)


@router.get("/settings/voice")
def setting(request: Request, owner: Owner) -> VoiceSetting:
    return voice.read(request.app.state.config, owner)


@router.put("/settings/voice")
def configure(request: Request, owner: Owner, data: SaveVoice) -> VoiceSetting:
    config = request.app.state.config
    if logged_in(request) != owner:
        raise AppError("login_required", "请重新登录。", 401)
    return voice.change(config, owner, data)


def _check(request: Request, owner: str, data: VoiceRequest):
    if logged_in(request) != owner:
        raise AppError("login_required", "请重新登录。", 401)
    voice.require(request.app.state.config, owner, data.revision)


@router.post("/reading/voice/check")
def installed(request: Request, owner: Owner, data: VoiceRequest) -> VoiceReady:
    _check(request, owner, data)
    if request.app.state.mac_speech.run(None) != "ready":
        raise AppError("voice_unavailable", "没有已安装的中文转写能力。", 503)
    _check(request, owner, data)
    return VoiceReady(revision=data.revision)


@router.post("/reading/voice/transcribe")
def transcribe(request: Request, owner: Owner, data: Recording) -> Transcript:
    _check(request, owner, data)
    pcm = voice.checked_pcm(data.wav)
    raw = request.app.state.mac_speech.run(pcm)
    _check(request, owner, data)
    with protect_credentials(request.app.state.config.read()):
        return Transcript(revision=data.revision, text=voice.checked_text(raw))
