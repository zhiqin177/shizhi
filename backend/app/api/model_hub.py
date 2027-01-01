"""Settings are available to the authenticated desktop owner only."""

from fastapi import APIRouter, Depends, Request

from app.api.routes import Owner, browser_cookie
from app.core.errors import AppError
from app.schemas import model_hub as spec
from app.schemas.contracts import ErrorBody
from app.services import model_hub as hub


def desktop(request: Request, owner: Owner):
    if request.app.state.demonstration:
        raise AppError("demo_only", "请在本机正式版核对模型服务。", 403)
    if request.query_params:
        raise AppError("invalid_input", "不接受查询参数。", 422)


router = APIRouter(
    prefix="/api/v1/settings/model-hub",
    dependencies=[Depends(desktop)],
    responses={
        n: {"model": ErrorBody} for n in (400, 401, 403, 404, 409, 413, 415, 422, 429, 500, 503)
    },
)


def _context(request, owner):
    return request.app.state, owner, request.cookies.get(browser_cookie(request))


@router.get("")
def read_hub(request: Request, owner: Owner) -> spec.Hub:
    return hub.inspect(*_context(request, owner))


@router.post("/catalog")
def catalog(request: Request, owner: Owner, data: spec.Draft) -> spec.Catalog:
    return hub.catalog(*_context(request, owner), data)


@router.put("/service")
def save_service(request: Request, owner: Owner, data: spec.SaveService) -> spec.Hub:
    return hub.save_service(*_context(request, owner), data)


@router.post("/verify")
def verify(request: Request, owner: Owner, data: spec.Verify) -> spec.Hub:
    return hub.verify(*_context(request, owner), data)


@router.put("/choices")
def choices(request: Request, owner: Owner, data: spec.SaveChoices) -> spec.Hub:
    return hub.save_choices(*_context(request, owner), data)
