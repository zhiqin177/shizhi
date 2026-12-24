"""The same local, authenticated API boundary as the provider settings."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from app.api.routes import JobID as Key
from app.api.routes import Owner
from app.core.errors import AppError
from app.models.library import SyncRun, now_ms
from app.repositories.audit import log
from app.repositories.owned import owned, writing
from app.schemas import library as contract
from app.schemas.collection import PreviewRequest, PreviewTimes
from app.schemas.contracts import ErrorBody
from app.services import collection, discovery, library, projects, sources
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


@router.post("/discovery/rescan")
def rescan(data: contract.Decision, request: Request, owner: Owner) -> contract.DiscoveryView:
    return discovery.refresh(request.app.state, owner, data.version)


@router.patch("/discovery")
def dismiss(data: contract.Decision, request: Request, owner: Owner) -> contract.DiscoveryView:
    return discovery.dismiss(request.app.state, owner, data.version)


@router.post("/discovery/connect", status_code=201)
def connect(data: contract.ConnectApps, request: Request, owner: Owner) -> contract.ConnectionResult:
    return discovery.connect(request.app.state, owner, data)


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
def start_sync(uid: Key, data: contract.Decision, request: Request, owner: Owner) -> contract.RunView:
    return request.app.state.scheduler.queue(owner, uid, data.version)


@router.get("/sync-runs/{uid}")
def get_sync(uid: Key, request: Request, owner: Owner) -> contract.RunView:
    with request.app.state.db() as db:
        return sources.run_view(owned(db, SyncRun, owner, uid))


@router.get("/library")
def list_entries(
    request: Request,
    owner: Owner,
    q: Annotated[str, Query(max_length=140)] = "",
    category: contract.EntryKind | None = None,
    source: contract.OriginKind | None = None,
    project_id: contract.Identifier | None = None,
    tag: Annotated[str, Query(max_length=32)] = "",
    favorite: bool = False,
    missing: bool = False,
    offset: Annotated[int, Query(ge=0, le=1000000)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
) -> contract.LibraryPage:
    with request.app.state.db() as db:
        return library.search(
            db,
            owner,
            q=q,
            category=category,
            source=source,
            project_id=project_id,
            tag=tag,
            favorite=favorite,
            missing=missing,
            offset=offset,
            limit=limit,
        )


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
        return library.detail(db, owner, uid)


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
    with writing(request.app.state.db) as db:
        return projects.create(db, owner, data)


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
