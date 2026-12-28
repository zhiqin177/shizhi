"""Desktop-only application settings; the discovery demo forbids all these writes."""

from fastapi import APIRouter, Request

from app.api.reading import reader_write
from app.api.routes import JobID, Owner
from app.schemas import app_profiles as spec
from app.schemas.contracts import ErrorBody
from app.services import app_profiles as service

router = APIRouter(
    prefix="/api/v1/discovery/profiles",
    responses={s: {"model": ErrorBody} for s in (400, 401, 403, 404, 409, 413, 415, 422, 500, 503)},
)


@router.get("")
def listing(request: Request, owner: Owner) -> list[spec.AppProfileCard]:
    with reader_write(request) as db:
        return service.listing(db, owner)


@router.post("/preview")
def preview(request: Request, owner: Owner, data: spec.Classification) -> spec.ClassificationPreview:
    with reader_write(request) as db:
        return service.preview(request.app.state, db, owner, data)


@router.post("/confirm")
def confirm(request: Request, owner: Owner, data: spec.ConfirmClassification) -> spec.AppProfileCard:
    with reader_write(request) as db:
        return service.confirm(request.app.state, db, owner, data)


def _change(request, owner, key, data):
    with reader_write(request) as db:
        return service.change(db, owner, key, data, request.app.state.scheduler.clock())


@router.put("/{key}/permission")
def permission(
    key: JobID, request: Request, owner: Owner, data: spec.ReadPermission
) -> spec.AppProfileCard:
    return _change(request, owner, key, data)


@router.put("/{key}/schedule")
def plan(key: JobID, request: Request, owner: Owner, data: spec.ProfilePlan) -> spec.AppProfileCard:
    return _change(request, owner, key, data)


@router.put("/{key}/collection")
def collection(
    key: JobID, request: Request, owner: Owner, data: spec.CollectionSwitch
) -> spec.AppProfileCard:
    return _change(request, owner, key, data)


@router.post("/access/preview")
def preview_access(request: Request, owner: Owner, data: spec.ToolRequest) -> spec.ToolPreview:
    with reader_write(request) as db:
        return service.preview_access(db, owner, data)


@router.post("/access/confirm")
def confirm_access(request: Request, owner: Owner, data: spec.ToolConfirm) -> spec.AppProfileCard:
    with reader_write(request) as db:
        return service.confirm_access(db, owner, data, request.app.state.scheduler.clock())
