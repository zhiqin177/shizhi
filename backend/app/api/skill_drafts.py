"""Authenticated local authoring. The existing six skills retain all execution authority."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from app.api.library import protect
from app.api.reading import reader_write
from app.api.routes import JobID, Owner, browser_cookie
from app.core.errors import conflict
from app.models.skill_drafts import SkillDraft
from app.repositories import sessions
from app.repositories.owned import owned
from app.schemas import skill_drafts as spec
from app.schemas.contracts import ErrorBody
from app.schemas.library import Decision, Deleted
from app.schemas.library_ask import Ask
from app.services import library_ask, model_choices, skill_authoring
from app.services import skill_drafts as drafts
from app.services import skill_tasks as tasks
from app.services.phones import snapshot

router = APIRouter(
    prefix="/api/v1/settings/skills",
    dependencies=[Depends(protect)],
    responses={
        n: {"model": ErrorBody} for n in (400, 401, 403, 404, 409, 413, 415, 422, 429, 500, 503)
    },
)


def check_session(request, db, owner):
    cfg = request.app.state.config.read()
    if sessions.active_owner(db, request.cookies.get(browser_cookie(request)), cfg.invite) != owner:
        raise conflict()


@router.get("")
def listing(
    request: Request,
    owner: Owner,
    offset: Annotated[int, Query(ge=0, le=1000000)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
) -> spec.SkillDraftCatalog:
    state = request.app.state
    with snapshot(state.db) as db:
        page = drafts.catalog(
            db, owner, offset, limit, getattr(state, "skill_writer", None) is not None
        )
        page.model_authoring = skill_authoring.availability(state, db, owner)
        return page


@router.post("", status_code=201)
def create(request: Request, owner: Owner, data: spec.Create) -> spec.SkillDraftCard:
    with reader_write(request) as db:
        return drafts.save(db, owner, data)


@router.post("/assist")
def assist(request: Request, owner: Owner, data: spec.Assist) -> spec.Proposal:
    state = request.app.state
    writer = getattr(state, "skill_writer", None) if data.mode == "assistant" else None
    with snapshot(state.db) as db:
        check_session(request, db, owner)
        row = tasks.setting(db, owner, data.skill)
        if not row or not row.enabled:
            writer = None
        elif writer is not None:
            tasks.active(db, owner, data.skill, data.skill_version)
    proposal = drafts.suggest(data, writer)
    with snapshot(state.db) as db:
        check_session(request, db, owner)
        if writer is not None:
            if writer is not state.skill_writer:
                raise conflict()
            tasks.active(db, owner, data.skill, data.skill_version)
    return proposal


@router.get("/{key}")
def get(key: JobID, request: Request, owner: Owner) -> spec.SkillDraftCard:
    with snapshot(request.app.state.db) as db:
        return drafts.detail(db, owner, owned(db, SkillDraft, owner, key))


@router.put("/{key}")
def edit(key: JobID, data: spec.Update, request: Request, owner: Owner) -> spec.SkillDraftCard:
    with reader_write(request) as db:
        return drafts.save(db, owner, data, key)


@router.put("/{key}/enabled")
def switch(
    key: JobID, data: spec.SkillDraftSwitch, request: Request, owner: Owner
) -> spec.SkillDraftCard:
    with reader_write(request) as db:
        return drafts.switch(db, owner, key, data)


@router.post("/{key}/preview")
def preview(
    key: JobID, data: spec.SkillDraftPreviewRequest, request: Request, owner: Owner
) -> spec.SkillDraftPreview:
    with reader_write(request) as db:
        return drafts.preview(db, owner, key, data)


@router.post("/{key}/recall")
def recall(
    key: JobID, data: spec.SkillLocalRecall, request: Request, owner: Owner
) -> spec.SkillLocalResult:
    """Run one built-in local lookup. Prose never selects a tool, destination or project."""

    def validate(db):
        check_session(request, db, owner)
        row = owned(db, SkillDraft, owner, key, data.version)
        if (
            row.skill != "research-recall"
            or row.generation != data.skill_version
            or row.question != data.question
        ):
            raise conflict()
        return tasks.active(db, owner, row.skill, row.generation)

    factory = request.app.state.db
    with snapshot(factory) as db:
        validate(db)
        choices = model_choices.choice_stamp(db, owner, "retrieval", "rerank")
    # Retrieval may be expensive. Do it without a write lock, and recheck before revealing a quote.
    answer = library_ask.ask(factory, owner, Ask(q=data.question))
    with reader_write(request) as db:
        parent = validate(db)
        if choices != model_choices.choice_stamp(db, owner, "retrieval", "rerank"):
            raise conflict()
        for citation in answer.items:
            library_ask._resolve(db, owner, citation)
        parent.uses += 1
        return spec.SkillLocalResult(
            id=key, version=data.version, skill_version=data.skill_version, answer=answer
        )


@router.delete("/{key}")
def remove(key: JobID, data: Decision, request: Request, owner: Owner) -> Deleted:
    with reader_write(request) as db:
        db.delete(owned(db, SkillDraft, owner, key, data.version))
    return Deleted()
