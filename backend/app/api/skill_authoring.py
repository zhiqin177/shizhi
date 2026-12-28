"""Owner-only confirmations separate from local templates and saved skills."""

from fastapi import APIRouter, Depends, Request

from app.api.library import protect
from app.api.reading import reader_write
from app.api.routes import Owner, browser_cookie
from app.core.errors import AppError, unavailable
from app.schemas import skill_authoring as spec
from app.schemas.contracts import ErrorBody
from app.services import skill_authoring as author

router = APIRouter(
    prefix="/api/v1/settings/skills/model",
    dependencies=[Depends(protect)],
    responses={
        n: {"model": ErrorBody} for n in (400, 401, 403, 404, 409, 413, 415, 422, 429, 500, 503)
    },
)


def cookie(request):
    return request.cookies.get(browser_cookie(request))


@router.post("/preview")
def preview(request: Request, owner: Owner, data: spec.AuthorIntent) -> spec.AuthorPreview:
    with reader_write(request) as db:
        return author.preview(request.app.state, db, owner, cookie(request), data)


@router.post("/confirm", status_code=202)
def confirm(request: Request, owner: Owner, data: spec.AuthorConfirm) -> spec.AuthorResult:
    state = request.app.state
    token = cookie(request)
    reserved = False
    try:
        with reader_write(request) as db:
            result = author.reserve(state, db, owner, token, data)
            reserved = state.agent.busy.acquire(blocking=False)
            if not reserved:
                raise AppError("busy", "另一项模型任务尚未完成，请稍后再确认。", 409)
        try:
            state.agent.pool.submit(author.run, state, owner, token, data)
        except RuntimeError:
            author.fail(state, owner, data.id)
            raise unavailable() from None
        reserved = False
        return result
    finally:
        if reserved:
            state.agent.busy.release()


@router.post("/result")
def result(request: Request, owner: Owner, data: spec.AuthorRequest) -> spec.AuthorResult:
    with reader_write(request) as db:
        return author.result(request.app.state, db, owner, cookie(request), data)


@router.post("/cancel")
def cancel(request: Request, owner: Owner, data: spec.AuthorCancel) -> spec.AuthorResult:
    with reader_write(request) as db:
        return author.cancel(request.app.state, db, owner, cookie(request), data.id)
