"""Authenticated local administration. No inbound connector, subscriptions or phone access."""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Request

from app.api.library import FreshReader, protect
from app.api.routes import JobID, Owner
from app.core.errors import AppError, conflict
from app.repositories.owned import writing
from app.schemas import skill_tasks as spec
from app.schemas.contracts import ErrorBody
from app.schemas.library import Decision, Deleted
from app.schemas.retrieval import Retrieve, Retrieved
from app.services import retrieval, skill_receiving
from app.services import skill_tasks as tasks
from app.services import task_receipts as receipts
from app.services.phones import snapshot

router = APIRouter(
    prefix="/api/v1",
    dependencies=[Depends(protect)],
    responses={
        n: {"model": ErrorBody} for n in (400, 401, 403, 404, 409, 413, 415, 422, 429, 500, 503)
    },
)
Part = Annotated[int, Path(ge=1, le=10000)]


def same(a, b):
    if a != b:
        raise AppError("login_required", "请重新登录。", 401)


@router.get("/skills")
def skills(request: Request, owner: Owner) -> list[spec.SkillView]:
    with snapshot(request.app.state.db) as db:
        return tasks.catalog(db, owner)


@router.put("/skills/{key}")
def configure(key: str, data: spec.SkillSwitch, request: Request, owner: Owner) -> spec.SkillView:
    with writing(request.app.state.db) as db:
        return tasks.switch(db, owner, key, data)


def _recall(data: Retrieve, request: Request, owner: Owner):
    key = "research-recall"
    with snapshot(request.app.state.db) as db:
        row = tasks.setting(db, owner, key)
        version = tasks.active(db, owner, key, row.version if row else 1).version
        result = retrieval.retrieve(db, owner, data)
        refs = retrieval.selected_versions(db, owner, data, result)
    return owner, version, refs, result


@router.post("/skills/research-recall/search")
def recall(
    request: Request, result: Annotated[tuple, Depends(_recall)], reader: FreshReader
) -> Retrieved:
    owner, version, refs, page = result
    same(owner, reader)
    with writing(request.app.state.db) as db:
        row = tasks.active(db, owner, "research-recall", version)
        if refs:
            retrieval.recheck(db, owner, refs, page)
        row.uses += 1
    return page


@router.post("/skill-tasks", status_code=201)
def prepare(data: spec.PrepareSkill, request: Request, owner: Owner) -> spec.TaskPreview:
    with writing(request.app.state.db) as db:
        return tasks.prepare(db, owner, data)


@router.get("/skill-tasks")
def list_tasks(
    request: Request, owner: Owner, offset: Annotated[int, Query(ge=0, le=1000000)] = 0
) -> list[spec.TaskCard]:
    with snapshot(request.app.state.db) as db:
        return tasks.tasks(db, owner, offset)


def _task(key: JobID, request: Request, owner: Owner):
    with snapshot(request.app.state.db) as db:
        return owner, tasks.preview(tasks.current(db, owner, key))


@router.get("/skill-tasks/{key}")
def read(
    request: Request, item: Annotated[tuple, Depends(_task)], reader: FreshReader
) -> spec.TaskPreview:
    owner, preview = item
    same(owner, reader)
    with snapshot(request.app.state.db) as db:
        tasks.current(db, owner, preview.id, preview.version)
    return preview


@router.post("/skill-tasks/{key}/queue")
def queue(key: JobID, data: spec.TaskQueueRequest, request: Request, owner: Owner) -> spec.TaskPreview:
    with writing(request.app.state.db) as db:
        return tasks.queue(db, owner, key, data, getattr(request.app.state, "skill_mailboxes", ()))


@router.delete("/skill-tasks/{key}")
def revoke(key: JobID, data: Decision, request: Request, owner: Owner) -> Deleted:
    with writing(request.app.state.db) as db:
        tasks.revoke(db, owner, key, data)
    return Deleted()


@router.post("/skill-tasks/{key}/parts")
def receive(key: JobID, data: spec.TaskFragment, request: Request, owner: Owner) -> spec.ReceiptUpdate:
    with writing(request.app.state.db) as db:
        skill_receiving.require_manual(db, owner, key)
        return spec.ReceiptUpdate.model_validate(tasks.accept(db, owner, key, data))


@router.get("/skill-tasks/{key}/progress")
def progress(
    key: JobID,
    request: Request,
    owner: Owner,
    after: Annotated[int, Query(ge=0, le=10000)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
) -> spec.ReceiptProgress:
    with snapshot(request.app.state.db) as db:
        tasks.current(db, owner, key)
        return receipts.progress(db, owner, key, after, limit)


def _piece(key: JobID, part: Part, request: Request, owner: Owner):
    with snapshot(request.app.state.db) as db:
        tasks.current(db, owner, key)
        return owner, key, part, receipts.detail(db, owner, key, part)


def _dispute(key: JobID, part: Part, request: Request, owner: Owner):
    with snapshot(request.app.state.db) as db:
        tasks.current(db, owner, key)
        return owner, key, part, receipts.dispute(db, owner, key, part)


def _fresh(request, item, reader, fetch):
    owner, key, part, previous = item
    same(owner, reader)
    with snapshot(request.app.state.db) as db:
        tasks.current(db, owner, key)
        if fetch(db, owner, key, part) != previous:
            raise conflict()
    return previous


@router.get("/skill-tasks/{key}/parts/{part}")
def piece(
    request: Request, item: Annotated[tuple, Depends(_piece)], reader: FreshReader
) -> spec.ReceiptDetail:
    return _fresh(request, item, reader, receipts.detail)


@router.get("/skill-tasks/{key}/disputes/{part}")
def dispute(
    request: Request, item: Annotated[tuple, Depends(_dispute)], reader: FreshReader
) -> spec.ReceiptDispute:
    return _fresh(request, item, reader, receipts.dispute)


@router.post("/skill-tasks/{key}/disputes/{part}")
def resolve(
    key: JobID, part: Part, data: spec.ReceiptDecision, request: Request, owner: Owner
) -> spec.ReceiptUpdate:
    with writing(request.app.state.db) as db:
        tasks.current(db, owner, key)
        return spec.ReceiptUpdate.model_validate(
            receipts.resolve(db, owner, key, part, data.choice, data.version)
        )
