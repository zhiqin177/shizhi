"""Local reading with separate, explicitly authorized model and evidence endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from app.api.companion_model import router as model_router
from app.api.library import FreshReader, protect
from app.api.reading import Context, Offset, Version, reader_write
from app.api.routes import JobID, Owner
from app.core.errors import AppError, conflict
from app.models.companion import Dialogue, ReadingPlace
from app.repositories.owned import owned
from app.schemas import companion as spec
from app.schemas.contracts import ErrorBody
from app.schemas.library import Decision, Deleted
from app.services import companion, companion_evidence, companion_routing
from app.services.phones import snapshot
from app.tools import accounts
from app.tools.documents import protect_credentials

router = APIRouter(
    prefix="/api/v1/reading",
    dependencies=[Depends(protect)],
    responses={
        n: {"model": ErrorBody} for n in (400, 401, 403, 404, 409, 413, 415, 422, 429, 500, 503)
    },
)
router.include_router(model_router)
Limit = Annotated[int, Query(ge=1, le=50)]


def _same(owner, reader):
    if owner != reader:
        raise AppError("login_required", "请重新登录。", 401)


def _delete(request, model, owner, key, data):
    with reader_write(request) as db:
        db.delete(owned(db, model, owner, key, data.version))
    return Deleted()


@router.get("/places")
def places(request: Request, owner: Owner, offset: Offset = 0, limit: Limit = 25) -> list[spec.Place]:
    with snapshot(request.app.state.db) as db:
        return companion.page(db, owner, ReadingPlace, offset, limit)


@router.put("/places/by-entry/{entry_id}")
def remember(request: Request, owner: Owner, entry_id: JobID, data: spec.RememberPlace) -> spec.Place:
    with reader_write(request) as db:
        return companion.remember(db, owner, entry_id, data)


def _resume(request: Request, owner: Owner, key: JobID, version: Version, context: Context = 0):
    with snapshot(request.app.state.db) as db:
        return owner, companion.resume(db, owner, key, version, context), context


@router.get("/places/{key}")
def resume(
    request: Request, item: Annotated[tuple, Depends(_resume)], reader: FreshReader
) -> spec.Resume:
    owner, result, context = item
    _same(owner, reader)
    with protect_credentials(request.app.state.config.read()), snapshot(request.app.state.db) as db:
        if companion.resume(db, reader, result.id, result.version, context) != result:
            raise conflict()
    return result


@router.delete("/places/{key}")
def forget(request: Request, owner: Owner, key: JobID, data: Decision) -> Deleted:
    return _delete(request, ReadingPlace, owner, key, data)


@router.post("/dialogues", status_code=201)
def begin_reader_dialogue(
    request: Request, owner: Owner, data: spec.BeginDialogue
) -> spec.DialogueCard:
    with reader_write(request) as db:
        return companion.begin(db, owner, data)


@router.get("/dialogues")
def dialogues(
    request: Request, owner: Owner, offset: Offset = 0, limit: Limit = 25
) -> list[spec.DialogueCard]:
    with snapshot(request.app.state.db) as db:
        return companion.page(db, owner, Dialogue, offset, limit)


def _dialogue(
    request: Request,
    owner: Owner,
    key: JobID,
    version: Version,
    offset: Offset = 0,
    limit: Limit = 10,
    context: Context = 0,
):
    args = owner, key, version, offset, limit, context
    with snapshot(request.app.state.db) as db:
        return args, companion.detail(db, *args)


@router.get("/dialogues/{key}")
def dialogue(
    request: Request, item: Annotated[tuple, Depends(_dialogue)], reader: FreshReader
) -> spec.DialogueView:
    args, prior = item
    _same(args[0], reader)
    with protect_credentials(request.app.state.config.read()), snapshot(request.app.state.db) as db:
        if companion.detail(db, *args) != prior:
            raise conflict()
    return prior


@router.put("/dialogues/{key}")
def revise_draft(
    request: Request, owner: Owner, key: JobID, data: spec.ReviseDraft
) -> spec.DialogueCard:
    with reader_write(request) as db:
        return companion.revise(db, owner, key, data)


def _prepare(request: Request, owner: Owner, key: JobID, data: spec.SubmitDraft):
    with snapshot(request.app.state.db) as db:
        return owner, key, data, companion.prepare(db, owner, key, data)


@router.post("/dialogues/{key}/turns", status_code=201)
def ask(
    request: Request, item: Annotated[tuple, Depends(_prepare)], reader: FreshReader
) -> spec.SentTurn:
    owner, key, data, pending = item
    _same(owner, reader)
    with reader_write(request) as db:
        return companion.submit(db, owner, key, data, pending)


@router.delete("/dialogues/{key}")
def clear_dialogue(request: Request, owner: Owner, key: JobID, data: Decision) -> Deleted:
    return _delete(request, Dialogue, owner, key, data)


def _eligible(state, digest):
    return state.companion_selector is not None and digest in state.companion_allowlist


@router.post("/dialogues/{key}/evidence/preview")
def preview_evidence(
    request: Request, owner: Owner, key: JobID, data: Decision
) -> spec.EvidencePreview:
    with reader_write(request) as db:
        current = companion_evidence.material(db, owner, key, data.version)
        return spec.EvidencePreview(
            version=data.version,
            binding=current.binding,
            eligible=_eligible(request.app.state, current.binding),
            **current.sample,
        )


@router.get("/dialogues/{key}/evidence/{request_id}")
def read_evidence(
    request: Request, owner: Owner, key: JobID, request_id: JobID, version: Version
) -> spec.EvidenceView:
    with reader_write(request) as db:
        current = companion_evidence.material(db, owner, key, version)
        row = companion_evidence.lookup(db, owner, key, version, request_id, current)
        return companion_evidence.render(row, current)


@router.post("/dialogues/{key}/evidence")
def check_evidence(
    request: Request, owner: Owner, key: JobID, data: spec.EvidenceRequest
) -> spec.EvidenceView:
    state = request.app.state
    selector = state.companion_selector

    def allowed():
        if selector is not state.companion_selector or not _eligible(state, data.binding):
            raise AppError("evidence_disabled", "这份材料未获发送许可，仍可在本机阅读。", 403)

    def resolve(db):
        current = companion_evidence.material(db, owner, key, data.version)
        if data.binding != current.binding:
            raise conflict()
        row = companion_evidence.lookup(db, owner, key, data.version, data.request_id, current)
        return current, row

    with reader_write(request) as db:
        source, row = resolve(db)
        if row is not None:
            return companion_evidence.render(row, source)
        allowed()
        claim = companion_evidence.reserve(db, owner, key, data, source)

    def pending(db):
        current, row = resolve(db)
        if row is None or row.id != claim or row.result is not None:
            raise conflict()
        allowed()
        return current, row

    # No write lock held during account checks or model work. Recheck again at
    # the transport boundary, after process startup and before either dispatch.
    def fresh():
        with reader_write(request) as db:
            pending(db)

    def invoke(arm, system, user):
        with accounts.guard_dispatch(fresh):
            return selector(arm, system, user)

    result = companion_routing.select(source.sample, invoke)
    with reader_write(request) as db:
        current, row = pending(db)
        return companion_evidence.render(row, current, result)
