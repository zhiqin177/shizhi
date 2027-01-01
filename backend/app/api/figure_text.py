"""Stored figures stay on this Mac. Remote reading accepts only a separate public PNG."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.api.library import FreshReader, _check_reader, protect
from app.api.model_hub import desktop
from app.api.routes import JobID, Owner, browser_cookie
from app.core.errors import conflict
from app.schemas import figure_text as spec
from app.schemas import figure_vision as vision
from app.schemas.contracts import ErrorBody
from app.services import figure_text, figure_vision, model_choices, model_hub, reading
from app.services.phones import snapshot
from app.tools.documents import protect_credentials

router = APIRouter(
    prefix="/api/v1/reading/pins",
    dependencies=[Depends(protect)],
    responses={
        n: {"model": ErrorBody} for n in (400, 401, 403, 404, 409, 413, 415, 422, 429, 500, 503)
    },
)


def _read(request: Request, owner: Owner, key: JobID, figure_id: JobID, data: spec.Request):
    args = owner, key, data.pin_version, figure_id, data.version, 0
    state = request.app.state
    with snapshot(state.db) as db:
        source = reading.original(db, *args)
        prior = model_choices.choice_stamp(db, owner, "vision")
    # Legacy clients still make an explicit OCR request when no preference was set.
    if prior:
        available = prior[0][2] == "ocr" and model_choices.ocr_available()
        with snapshot(state.db) as db:
            if prior != model_choices.choice_stamp(db, owner, "vision"):
                raise conflict()
            cfg = state.config.read()
            route = model_hub.resolve(state, owner, "vision", cfg, db=db)
            if route is None:
                choice = model_choices.resolve(db, owner, state, cfg.public, "vision", vision=available)
                if choice.selected == "local":
                    return args, source, None, prior, True
                if choice.selected not in ("ocr", "off"):
                    raise conflict()
        # A selected cloud model (or its local fallback) applies exclusively to
        # a new public image. The explicit OCR action on a saved figure stays local.
    return args, source, figure_text.inspect(source), prior, False


@router.post("/{key}/figures/{figure_id}/text")
def read_text(
    request: Request, item: Annotated[tuple, Depends(_read)], reader: FreshReader
) -> spec.Text:
    args, source, result, prior, view_only = item
    _check_reader(args[0], reader)
    state = request.app.state
    with protect_credentials(state.config.read()), snapshot(state.db) as db:
        if prior != model_choices.choice_stamp(db, args[0], "vision") or source != reading.original(
            db, *args
        ):
            raise conflict()
        response = figure_text.answer(source, result)
        if view_only:
            response.message = "已选择本机原图回查，没有识别或发送图片。"
        return response


@router.post("/vision/preview", dependencies=[Depends(desktop)])
def preview_public(
    request: Request, owner: Owner, data: vision.FigureVisionPreview
) -> vision.FigureVisionOffer:
    return figure_vision.preview(
        request.app.state, owner, request.cookies.get(browser_cookie(request)), data
    )


@router.post("/vision/confirm", dependencies=[Depends(desktop)])
def read_public(
    request: Request, owner: Owner, data: vision.FigureVisionConfirm
) -> vision.FigureVisionResult:
    return figure_vision.confirm(
        request.app.state, owner, request.cookies.get(browser_cookie(request)), data
    )
