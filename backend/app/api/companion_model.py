"""Model routes are mounted only inside the protected desktop reading router."""

from fastapi import APIRouter, Request

from app.api.reading import reader_write
from app.api.routes import Owner, browser_cookie
from app.core.errors import AppError, unavailable
from app.schemas import companion_model as spec
from app.services import companion_material as material
from app.services import companion_model as service

router = APIRouter(prefix="/companion/model")


def _token(request):
    return request.cookies.get(browser_cookie(request))


@router.post("/preview")
def preview(request: Request, owner: Owner, data: spec.CompanionIntent) -> spec.CompanionPreview:
    state = request.app.state
    stamp = material.prepare(state.db, owner, data.source)
    with reader_write(request) as db:
        return service.preview(state, db, owner, _token(request), data, stamp)


@router.post("/confirm", status_code=202)
def confirm(request: Request, owner: Owner, data: spec.CompanionConfirm) -> spec.CompanionResult:
    state = request.app.state
    token = _token(request)
    if not state.agent.busy.acquire(blocking=False):
        raise AppError("busy", "另一项模型任务尚未完成，请稍后再确认。", 409)
    try:
        with reader_write(request) as db:
            result = service.reserve(state, db, owner, token, data)
        try:
            state.agent.pool.submit(service.run, state, owner, token, data)
        except RuntimeError:
            service.fail(state, owner, data.id)
            raise unavailable() from None
        return result
    except Exception:
        state.agent.busy.release()
        raise


@router.post("/result")
def result(request: Request, owner: Owner, data: spec.CompanionTicket) -> spec.CompanionResult:
    with reader_write(request) as db:
        return service.result(request.app.state, db, owner, _token(request), data)


@router.post("/cancel")
def cancel(request: Request, owner: Owner, data: spec.CompanionCancel) -> spec.CompanionResult:
    with reader_write(request) as db:
        return service.cancel(request.app.state, db, owner, _token(request), data)
