"""The same local, authenticated API boundary as the provider settings."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from app.api import project_folder
from app.api.routes import JobID as Key
from app.api.routes import Owner, logged_in
from app.core.errors import AppError
from app.models.library import SyncRun, now_ms
from app.repositories.audit import log
from app.repositories.owned import owned, writing
from app.schemas import library as contract
from app.schemas import library_ask as questions
from app.schemas import source_schedules as schedules
from app.schemas import topic_recall as discovery_spec
from app.schemas.collection import PreviewRequest, PreviewTimes
from app.schemas.contracts import ErrorBody
from app.schemas.discovery_locations import DiscoveryLocations
from app.schemas.project_hints import ProjectAppRef, ProjectConnection, RecognizeProjects
from app.schemas.project_topics import Reference, ReferenceQuery, TopicPage, TopicQuery
from app.schemas.retrieval import Retrieve, Retrieved
from app.services import (
    collection,
    discovery,
    library,
    library_ask,
    project_hints,
    project_topics,
    projects,
    provenance,
    retrieval,
    source_schedules,
    sources,
    topic_recall,
)
from app.tools import documents


async def protect(request: Request, owner: Owner):
    with documents.protect_credentials(request.app.state.config.read()):
        yield


router = APIRouter(
    dependencies=[Depends(protect)],
    prefix="/api/v1",
    responses={
        code: {"model": ErrorBody} for code in (400, 401, 403, 404, 409, 413, 415, 422, 429, 500, 503)
    },
)


@router.get("/workspace", response_model_exclude_none=True)
def workspace(request: Request, owner: Owner) -> contract.Workspace:
    state = request.app.state
    return contract.Workspace(
        demonstration=state.demonstration,
        discovery_enabled=True if state.discoverer is not None else None,
        **discovery.notice(state, owner),
    )


@router.get("/discovery")
def installations(request: Request, owner: Owner) -> contract.DiscoveryView:
    return discovery.report(request.app.state, owner)


@router.put("/discovery/scan")
def set_scan(data: contract.ScanPermission, request: Request, owner: Owner) -> contract.DiscoveryView:
    return discovery.configure(request.app.state, owner, data)


@router.put("/discovery/locations")
def save_locations(data: DiscoveryLocations, request: Request, owner: Owner) -> contract.DiscoveryView:
    return discovery.save_locations(request.app.state, owner, data)


@router.post("/discovery/rescan")
def rescan(data: contract.Decision, request: Request, owner: Owner) -> contract.DiscoveryView:
    return discovery.refresh(request.app.state, owner, data.version)


@router.patch("/discovery")
def dismiss(data: contract.Decision, request: Request, owner: Owner) -> contract.DiscoveryView:
    return discovery.dismiss(request.app.state, owner, data.version)


@router.post("/discovery/connect", status_code=201)
def connect(
    data: contract.ConnectApps, request: Request, owner: Owner
) -> ProjectConnection | contract.ConnectionResult:
    state = request.app.state
    if not data.recognize_projects:
        return discovery.connect(state, owner, data)
    if request.query_params:
        raise AppError("invalid_input", "不接受查询参数。", 422)

    def recheck(db):
        return project_folder.recheck_owner(request, db, owner)

    with state.db() as db:
        recheck(db)
        project_hints.desktop(db, state)
    # App discovery itself is not a grant. Only the sources actually confirmed
    # in this transaction can contribute to the automatic, one-time suggestion.
    receipt = discovery.connect(state, owner, data)
    selected = RecognizeProjects(
        confirm=True,
        scope="selected_projects_once",
        sources=[ProjectAppRef(source_id=s.id, version=s.version) for s in receipt.sources],
    )
    suggestions = project_hints.recognize(
        state, owner, selected, recheck, project_folder.selection_session(request, owner)
    )
    return ProjectConnection(sources=receipt.sources, version=receipt.version, projects=suggestions)


@router.post("/collection/preview")
def schedule_preview(data: PreviewRequest, request: Request, owner: Owner) -> PreviewTimes:
    state = request.app.state
    # The demo replays dated articles, but new settings refer to the actual time.
    now = now_ms() if state.demonstration else state.scheduler.clock()
    if data.anchor is not None and data.anchor > now:
        raise AppError("invalid_anchor", "收集起点不能晚于当前时间。", 422)
    return PreviewTimes(
        as_of=now,
        schedule=data.schedule,
        next_runs=collection.upcoming(data.schedule, now, anchor=data.anchor),
    )


@router.post("/settings/source-schedules")
def schedule_group(
    data: schedules.ScheduleGroup, request: Request, owner: Owner
) -> schedules.SavedGroup:
    if request.query_params:
        raise AppError("invalid_input", "不接受查询参数。", 422)
    state = request.app.state
    with writing(state.db) as db:
        with documents.protect_credentials(project_folder.recheck_owner(request, db, owner)):
            saved = source_schedules.save(db, owner, data, state.scheduler.clock())
            project_folder.recheck_owner(request, db, owner)
    return saved


@router.get("/sources")
def list_sources(request: Request, owner: Owner) -> list[contract.SourceView]:
    with request.app.state.db() as db:
        return sources.listing(db, owner)


@router.post("/sources/pick")
def pick_source(data: contract.PickRequest, owner: Owner) -> contract.PickResult:
    return sources.pick(data.kind)


@router.post("/sources", status_code=201)
def add_source(data: contract.SourceCreate, request: Request, owner: Owner) -> contract.SourceView:
    with writing(request.app.state.db) as db:
        return sources.create(db, owner, data, now=request.app.state.scheduler.clock())


@router.patch("/sources/{uid}")
def edit_source(
    uid: Key, data: contract.SourceChoice, request: Request, owner: Owner
) -> contract.SourceView:
    with writing(request.app.state.db) as db:
        return sources.change(db, owner, uid, data, now=request.app.state.scheduler.clock())


@router.post("/sources/{uid}/sync", status_code=202)
def start_sync(
    uid: Key, data: contract.SyncDecision, request: Request, owner: Owner
) -> contract.RunView:
    return request.app.state.scheduler.queue(owner, uid, data.version, window=data.window)


@router.get("/sync-runs/{uid}")
def get_sync(uid: Key, request: Request, owner: Owner) -> contract.RunView:
    with request.app.state.db() as db:
        return sources.run_view(owned(db, SyncRun, owner, uid))


# Resolve the same login dependency again *after* all reads, including
# when the application supplies its own owner resolver.
FreshReader = Annotated[str, Depends(logged_in, use_cache=False)]


def _check_reader(previous, current):
    if previous != current:
        raise AppError("login_required", "请先使用本机邀请码登录。", 401)


def _list_entries(
    request: Request,
    owner: Owner,
    q: Annotated[str, Query(max_length=140)] = "",
    category: contract.EntryKind | None = None,
    source: contract.OriginKind | None = None,
    project_id: contract.Identifier | None = None,
    tag: Annotated[str, Query(max_length=32)] = "",
    favorite: bool = False,
    missing: bool = False,
    readable_only: bool = False,
    offset: Annotated[int, Query(ge=0, le=1000000)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
) -> tuple[str, contract.LibraryPage]:
    with request.app.state.db() as db:
        # The count, selected entries, tags and origin clocks belong to one read.
        db.connection().exec_driver_sql("BEGIN")
        page = library.search(
            db,
            owner,
            q=q,
            category=category,
            source=source,
            project_id=project_id,
            tag=tag,
            favorite=favorite,
            missing=missing,
            readable_only=readable_only,
            offset=offset,
            limit=limit,
        )
    return owner, page


@router.get("/library")
def list_entries(
    result: Annotated[tuple[str, contract.LibraryPage], Depends(_list_entries)], reader: FreshReader
) -> contract.LibraryPage:
    owner, page = result
    _check_reader(owner, reader)
    return page


def _retrieve(data: Retrieve, request: Request, owner: Owner) -> tuple[str, Retrieved]:
    with request.app.state.db() as db:
        db.connection().exec_driver_sql("BEGIN")
        page = retrieval.retrieve(db, owner, data)
        versions = retrieval.selected_versions(db, owner, data, page)
    if versions:
        with request.app.state.db() as db:
            db.connection().exec_driver_sql("BEGIN")
            retrieval.recheck(db, owner, versions, page)
    return owner, page


@router.post("/library/retrieve")
def retrieve(
    result: Annotated[tuple[str, Retrieved], Depends(_retrieve)], reader: FreshReader
) -> Retrieved:
    """Bind quotes within one snapshot; reject changed or withdrawn references before returning."""
    owner, page = result
    _check_reader(owner, reader)
    return page


def _ask(data: questions.Ask, request: Request, owner: Owner) -> tuple[str, questions.Answer]:
    return owner, library_ask.ask(request.app.state.db, owner, data)


@router.post("/library/ask")
def ask(
    result: Annotated[tuple[str, questions.Answer], Depends(_ask)], reader: FreshReader
) -> questions.Answer:
    owner, page = result
    _check_reader(owner, reader)
    return page


def _ask_reference(
    data: questions.Citation, request: Request, owner: Owner
) -> tuple[str, questions.Reference]:
    return owner, library_ask.reference(request.app.state.db, owner, data)


@router.post("/library/ask/reference")
def ask_reference(
    result: Annotated[tuple[str, questions.Reference], Depends(_ask_reference)], reader: FreshReader
) -> questions.Reference:
    owner, page = result
    _check_reader(owner, reader)
    return page


@router.post("/library/import")
def upload(data: contract.Upload, request: Request, owner: Owner) -> contract.UploadResult:
    name = documents.safe_filename(data.filename)
    raw = documents.decode_upload(data.content)
    text = documents.extract(name, raw)
    with writing(request.app.state.db) as db:
        action, row = library.put_report(db, owner, name, text, len(raw), category=data.category)
        log(db, owner, "manual_import", action, row.id if row else None)
        return contract.UploadResult(
            action=action, entry=library.detail(db, owner, row.id) if row else None
        )


@router.get("/library/{uid}")
def entry(uid: Key, request: Request, owner: Owner) -> contract.Detail:
    with request.app.state.db() as db:
        # Keep the current revision and its directory in one SQLite read snapshot.
        db.connection().exec_driver_sql("BEGIN")
        return library.detail(db, owner, uid)


@router.get("/library/{uid}/evidence")
def entry_evidence(
    uid: Key,
    request: Request,
    owner: Owner,
    edition_id: contract.Identifier | None = None,
    source_id: contract.Identifier | None = None,
    version: Annotated[int | None, Query(ge=1)] = None,
) -> contract.EntryEvidence:
    """Resolve fields and retained content matches, optionally within one linked grant."""
    with request.app.state.db() as db:
        db.connection().exec_driver_sql("BEGIN")
        return provenance.evidence(
            db, owner, uid, edition_id=edition_id, version=version, source_id=source_id
        )


@router.get("/library/{uid}/versions")
def earlier_versions(
    uid: Key, before: contract.Identifier, request: Request, owner: Owner
) -> contract.RevisionPage:
    with request.app.state.db() as db:
        db.connection().exec_driver_sql("BEGIN")
        return library.earlier_versions(db, owner, uid, before)


@router.get("/library/{uid}/versions/{edition_id}")
def revision(uid: Key, edition_id: Key, request: Request, owner: Owner) -> contract.RevisionBody:
    with request.app.state.db() as db:
        return library.edition_body(db, owner, uid, edition_id)


@router.patch("/library/{uid}")
def edit_entry(uid: Key, data: contract.LibraryEdit, request: Request, owner: Owner) -> contract.Detail:
    with writing(request.app.state.db) as db:
        return library.edit(db, owner, uid, data)


@router.put("/library/{uid}/project")
def link(uid: Key, data: contract.Link, request: Request, owner: Owner) -> contract.Detail:
    with writing(request.app.state.db) as db:
        return library.link(db, owner, uid, data)


@router.put("/library/{uid}/group")
def group(uid: Key, data: contract.Group, request: Request, owner: Owner) -> contract.Detail:
    with writing(request.app.state.db) as db:
        return library.regroup(db, owner, uid, data)


@router.delete("/library/{uid}")
def remove(uid: Key, data: contract.Decision, request: Request, owner: Owner) -> contract.Deleted:
    with writing(request.app.state.db) as db:
        library.remove(db, owner, uid, data.version)
    return contract.Deleted()


@router.get("/projects")
def list_projects(request: Request, owner: Owner) -> contract.ProjectList:
    with request.app.state.db() as db:
        return projects.listing(db, owner, at=request.app.state.scheduler.clock())


@router.post("/projects", status_code=201)
def create_project(
    data: contract.ProjectCreate, request: Request, owner: Owner
) -> contract.ProjectDetail:
    if data.verify_folder:
        projects.check_fields(data.model_dump(mode="json"))
        observation = project_folder.choose(request, owner)
        with writing(request.app.state.db) as db:
            with documents.protect_credentials(project_folder.recheck_owner(request, db, owner)):
                return projects.create(db, owner, data, observation=observation)
    with writing(request.app.state.db) as db:
        return projects.create(db, owner, data)


def _topic_page(data: TopicQuery, request: Request, owner: Owner) -> tuple[str, TopicPage]:
    state = request.app.state
    return owner, project_topics.read(state.db, owner, data, state.scheduler.clock())


@router.post("/projects/topics")
def topic_page(
    result: Annotated[tuple[str, TopicPage], Depends(_topic_page)], reader: FreshReader
) -> TopicPage:
    previous, page = result
    _check_reader(previous, reader)
    return page


def _recall(
    data: discovery_spec.Query, request: Request, owner: Owner
) -> tuple[str, discovery_spec.Page]:
    state = request.app.state
    return owner, topic_recall.read(state.db, owner, data, state.scheduler.clock())


@router.post("/projects/topics/recall")
def topic_candidates(
    result: Annotated[tuple[str, discovery_spec.Page], Depends(_recall)], reader: FreshReader
) -> discovery_spec.Page:
    previous, page = result
    _check_reader(previous, reader)
    return page


def _topic_reference(data: ReferenceQuery, request: Request, owner: Owner) -> tuple[str, Reference]:
    state = request.app.state
    return owner, project_topics.reference(state.db, owner, data, state.scheduler.clock())


@router.post("/projects/topics/reference")
def topic_reference(
    result: Annotated[tuple[str, Reference], Depends(_topic_reference)], reader: FreshReader
) -> Reference:
    previous, ref = result
    _check_reader(previous, reader)
    return ref


@router.get("/projects/{uid}")
def project(uid: Key, request: Request, owner: Owner) -> contract.ProjectDetail:
    with request.app.state.db() as db:
        return projects.detail(db, owner, uid)


@router.patch("/projects/{uid}")
def edit_project(
    uid: Key, data: contract.ProjectEdit, request: Request, owner: Owner
) -> contract.ProjectDetail:
    with writing(request.app.state.db) as db:
        return projects.edit(db, owner, uid, data)


@router.post("/changes/{uid}/review")
def review(uid: Key, data: contract.Review, request: Request, owner: Owner) -> contract.ProjectDetail:
    with writing(request.app.state.db) as db:
        return projects.review(db, owner, uid, data)
