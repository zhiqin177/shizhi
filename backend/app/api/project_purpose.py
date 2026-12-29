"""Same-origin desktop authoring only. No operation here writes a project."""

from fastapi import APIRouter, Depends, Request

from app.api.library import protect
from app.api.reading import reader_write
from app.api.routes import Owner, browser_cookie
from app.core.errors import AppError, unavailable
from app.schemas import project_purpose as spec
from app.schemas.contracts import ErrorBody
from app.services import project_purpose as purpose


def _desktop(request: Request):
    host = request.headers.get("host", "")
    if (
        request.app.state.demonstration
        or request.url.query
        or len(request.headers.getlist("host")) != 1
        or request.headers.getlist("origin") != ["http://" + host]
        or request.headers.getlist("sec-fetch-site") not in ([], ["same-origin"])
    ):
        raise AppError("permission_denied", "请从本机正式阅读页操作。", 403)


router = APIRouter(
    prefix="/api/v1/reading/project-purpose",
    dependencies=[Depends(protect), Depends(_desktop)],
    responses={
        n: {"model": ErrorBody} for n in (400, 401, 403, 404, 409, 413, 415, 422, 429, 500, 503)
    },
)


def _cookie(request):
    return request.cookies.get(browser_cookie(request))


@router.post("/preview")
def preview(
    request: Request, owner: Owner, data: spec.ProjectPurposeIntent
) -> spec.ProjectPurposePreview:
    with reader_write(request) as db:
        return purpose.preview(request.app.state, db, owner, _cookie(request), data)


@router.post("/confirm", status_code=202)
def confirm(
    request: Request, owner: Owner, data: spec.ProjectPurposeConfirm
) -> spec.ProjectPurposeResult:
    state = request.app.state
    token = _cookie(request)
    reserved = False
    try:
        with reader_write(request) as db:
            result = purpose.reserve(state, db, owner, token, data)
            reserved = state.agent.busy.acquire(blocking=False)
            if not reserved:
                raise AppError("busy", "另一项模型任务尚未完成，请稍后再确认。", 409)
        try:
            state.agent.pool.submit(purpose.run, state, owner, token, data)
        except RuntimeError:
            purpose.fail(state, owner, data.id)
            raise unavailable() from None
        reserved = False
        return result
    finally:
        if reserved:
            state.agent.busy.release()


@router.post("/result")
def result(
    request: Request, owner: Owner, data: spec.ProjectPurposeRequest
) -> spec.ProjectPurposeResult:
    with reader_write(request) as db:
        return purpose.result(request.app.state, db, owner, _cookie(request), data)


@router.post("/cancel")
def cancel(
    request: Request, owner: Owner, data: spec.ProjectPurposeCancel
) -> spec.ProjectPurposeResult:
    with reader_write(request) as db:
        return purpose.cancel(request.app.state, db, owner, _cookie(request), data.id)
