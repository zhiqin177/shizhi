"""Only the desktop owner may enroll a directory. No location is accepted over HTTP."""

from pathlib import Path

from fastapi import APIRouter, Depends, Request

from app.api.library import protect
from app.api.project_folder import recheck_owner
from app.api.routes import JobID, Owner
from app.core.errors import AppError
from app.models.project_index import ProjectRoot
from app.repositories.owned import owned, snapshot, writing
from app.schemas import project_index as spec
from app.schemas.contracts import ErrorBody
from app.schemas.library import Decision
from app.services import project_index as service
from app.services.projects import folder_required
from app.tools import project_folder
from app.tools.documents import protect_credentials


def desktop(request: Request, owner: Owner):
    state = request.app.state
    if request.query_params:
        raise AppError("invalid_input", "不接受查询参数。", 422)
    with state.db() as db:
        if state.demonstration or not folder_required(db):
            raise AppError("restricted_mode", "请在本机正式版核对项目目录。", 403)


router = APIRouter(
    prefix="/api/v1/reading/project-index",
    dependencies=[Depends(desktop), Depends(protect)],
    responses={c: {"model": ErrorBody} for c in (400, 401, 403, 404, 409, 413, 415, 422, 500, 503)},
)


@router.get("")
def index(request: Request, owner: Owner) -> spec.Index:
    with snapshot(request.app.state.db) as db:
        data = service.listing(db, owner)
    with request.app.state.db() as db:
        recheck_owner(request, db, owner)
    return data


@router.post("/choose")
def choose(request: Request, owner: Owner, data: spec.Choose) -> spec.Index:
    state = request.app.state
    if not state.project_picker.acquire(blocking=False):
        raise AppError("project_picker_busy", "请先完成已打开的文件夹选择。", 409)
    try:
        with state.db() as db:
            recheck_owner(request, db, owner)
        selected = project_folder.select_root()
        with state.db() as db:
            config = recheck_owner(request, db, owner)
        with protect_credentials(config):
            result = project_folder.scan_root(selected, state.config.paths.data)
        with writing(state.db) as db:
            with protect_credentials(recheck_owner(request, db, owner)):
                service.enroll(
                    db, owner, str(Path(selected)), result, data.automatic, state.scheduler.clock()
                )
                return service.listing(db, owner)
    finally:
        state.project_picker.release()


@router.post("/{key}/refresh")
def refresh(request: Request, owner: Owner, key: JobID, data: Decision) -> spec.Index:
    request.app.state.project_checks.refresh(
        owner, key, data.version, session=lambda db: recheck_owner(request, db, owner)
    )
    return index(request, owner)


@router.post("/{key}/schedule")
def schedule(request: Request, owner: Owner, key: JobID, data: spec.Schedule) -> spec.Index:
    state = request.app.state
    with writing(state.db) as db:
        recheck_owner(request, db, owner)
        root = owned(db, ProjectRoot, owner, key, data.version)
        service.schedule(db, root, data.automatic, state.scheduler.clock())
        result = service.listing(db, owner)
    state.project_checks.cancel(owner, key)
    return result


@router.post("/{key}/revoke")
def revoke(request: Request, owner: Owner, key: JobID, data: Decision) -> spec.Index:
    state = request.app.state
    with writing(state.db) as db:
        recheck_owner(request, db, owner)
        service.revoke(db, owned(db, ProjectRoot, owner, key, data.version))
        result = service.listing(db, owner)
    state.project_checks.cancel(owner, key)
    return result


@router.post("/{key}/review")
def review(request: Request, owner: Owner, key: JobID, data: spec.Review) -> spec.Index:
    state = request.app.state
    observation = None
    if data.action in ("add", "bind"):
        with snapshot(state.db) as db:
            config = recheck_owner(request, db, owner)
            root, item = service.target(db, owner, key, data)
            path, identity, location = root.location, root.identity, item.location
        with protect_credentials(config):
            observation = project_folder.inspect_member(
                path, state.config.paths.data, identity, location
            )
    with writing(state.db) as db:
        with protect_credentials(recheck_owner(request, db, owner)):
            service.review(db, owner, key, data, observation)
            return service.listing(db, owner)


@router.get("/pending")
def pending(request: Request, owner: Owner) -> spec.Pending:
    with snapshot(request.app.state.db) as db:
        data = service.pending(db, owner)
    with request.app.state.db() as db:
        recheck_owner(request, db, owner)
    return data


@router.get("/choices")
def choices(request: Request, owner: Owner) -> spec.Choices:
    with snapshot(request.app.state.db) as db:
        data = service.choices(db, owner)
    with request.app.state.db() as db:
        recheck_owner(request, db, owner)
    return data


@router.post("/{key}/add-candidates")
def add_candidates(request: Request, owner: Owner, key: JobID, data: spec.AddCandidates) -> spec.Index:
    state = request.app.state
    with state.project_checks.reserve(owner, key) as cancelled:
        with snapshot(state.db) as db:
            config = recheck_owner(request, db, owner)
            root, items = service.batch_targets(db, owner, key, data)
            path, identity = root.location, root.identity
            locations = [item.location for item in items]

        def before_member():
            # Each next folder requires the same live session and grant.
            with state.db() as db:
                recheck_owner(request, db, owner)
                owned(db, ProjectRoot, owner, key, data.version)

        with protect_credentials(config):
            observations = project_folder.inspect_members(
                path,
                state.config.paths.data,
                identity,
                locations,
                lambda: not cancelled.is_set(),
                before_member,
            )
        with writing(state.db) as db:
            with protect_credentials(recheck_owner(request, db, owner)):
                if cancelled.is_set():
                    raise AppError("project_scan_revoked", "本次核对已取消。", 409)
                service.add_candidates(db, owner, key, data, observations)
                result = service.listing(db, owner)
                recheck_owner(request, db, owner)
                return result
