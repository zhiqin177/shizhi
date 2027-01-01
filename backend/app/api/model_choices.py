"""Choosing a model is not permission to use an external provider."""

from fastapi import APIRouter, Depends, Request

from app.api.library import protect
from app.api.reading import reader_write
from app.api.routes import Owner
from app.core.errors import conflict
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
    return _catalog(request, owner)


@router.get("/summary")
def summary(request: Request, owner: Owner) -> spec.SavedModels:
    # Visiting the shared settings screen must not launch capability probes.
    state = request.app.state
    with reader_write(request) as db:
        cfg = state.config.read().public
        saved = []
        for task in service.TASKS:
            item = service.view(db, owner, state, cfg, task, False)
            option = next((o for o in item.options if o.key == item.selected), None)
            deferred = bool(option and item.selected in ("ocr", "embedding"))
            saved.append(
                spec.SavedModelChoice(
                    task=task,
                    selected=item.selected,
                    label=option.label if option else "不可用",
                    # A saved label does not verify a local capability.
                    deferred=deferred,
                    review=not option or (item.needs_confirmation and not deferred),
                )
            )
        return spec.SavedModels(items=saved)


@router.put("")
def save_choices(request: Request, owner: Owner, data: spec.ChoiceBatch) -> spec.ModelChoiceCatalog:
    return _catalog(request, owner, data)


def _catalog(request: Request, owner: str, changes: spec.ChoiceBatch | None = None):
    state = request.app.state
    vision = service.ocr_available()
    vectors = service.vector_available(state)
    with reader_write(request) as db:
        cfg = state.config.read().public
        if changes is not None:
            # One form, one transaction. A stale last row rolls back the previous writes.
            if cfg.revision != changes.revision:
                raise conflict()
            for item in changes.items:
                selection = spec.ModelChoiceSelection(
                    version=item.version, choice=item.choice, confirm=changes.confirm
                )
                service.save(db, owner, state, cfg, item.task, selection, vision, vectors)
            if state.config.read().public.revision != changes.revision:
                raise conflict()
        return spec.ModelChoiceCatalog(
            revision=cfg.revision,
            items=[service.view(db, owner, state, cfg, t, vision, vectors) for t in service.TASKS],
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
