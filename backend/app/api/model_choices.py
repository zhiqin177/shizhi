"""Choosing a model is not permission to use an external provider."""

from fastapi import APIRouter, Depends, Request

from app.api.library import protect
from app.api.reading import reader_write
from app.api.routes import Owner
from app.schemas import model_choices as spec
from app.schemas.contracts import ErrorBody
from app.services import model_choices as service

router = APIRouter(
    prefix="/api/v1/settings/models",
    dependencies=[Depends(protect)],
    responses={n: {"model": ErrorBody} for n in (400, 401, 403, 404, 409, 413, 415, 422, 500)},
)


@router.get("")
def choices(request: Request, owner: Owner) -> spec.ModelChoiceCatalog:
    state = request.app.state
    vision = service.ocr_available()
    vectors = service.vector_available(state)
    with reader_write(request) as db:
        cfg = state.config.read().public
        return spec.ModelChoiceCatalog(
            items=[service.view(db, owner, state, cfg, t, vision, vectors) for t in service.TASKS]
        )


@router.put("/{task}")
def select(
    request: Request, owner: Owner, task: spec.Task, data: spec.ModelChoiceSelection
) -> spec.ModelChoiceItem:
    state = request.app.state
    vision = task == "vision" and service.ocr_available()
    vectors = service.vector_available(state) if task in ("retrieval", "rerank") else None
    with reader_write(request) as db:
        return service.save(db, owner, state, state.config.read().public, task, data, vision, vectors)
