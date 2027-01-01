"""Only the desktop owner may enroll a directory. No location is accepted over HTTP."""

from pathlib import Path

from fastapi import APIRouter, Depends, Request

from app.api.library import protect
from app.api.project_folder import recheck_owner
from app.api.project_folder import selection_session as _selection_session
from app.api.routes import JobID, Owner
from app.core.errors import AppError
from app.models.project_index import ProjectRoot
from app.repositories.owned import owned, snapshot, writing
from app.schemas import project_daily as daily_spec
from app.schemas import project_hints as hints_spec
from app.schemas import project_index as spec
from app.schemas.contracts import ErrorBody
from app.schemas.library import Decision, ProjectCreate, ProjectDetail
from app.services import project_daily, project_hints, project_import, projects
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


@router.post("/manual/preview")
def preview_folder(request: Request, owner: Owner, data: spec.FolderPick) -> spec.FolderPreview:
    state = request.app.state
    projects.check_fields({"name": data.name})
    if not state.project_picker.acquire(blocking=False):
        raise AppError("project_picker_busy", "请先完成已打开的文件夹选择。", 409)
    try:
        _selection_session(request, owner)
        selected = project_folder.select_folder()
        with state.db() as db:
            config = recheck_owner(request, db, owner)
        with protect_credentials(config):
            proof = project_folder.inspect_selected(selected, state.config.paths.data)
            tag = _selection_session(request, owner)
            return state.project_selections.add(owner, tag, data.name, selected, proof)
    finally:
        state.project_picker.release()


@router.post("/manual/cancel")
def cancel_folder(request: Request, owner: Owner, data: spec.FolderCancel) -> spec.FolderReleased:
    tag = _selection_session(request, owner)
    item = request.app.state.project_selections.discard(data.id, owner, tag)
    return spec.FolderReleased(discarded=item is not None)


@router.post("/manual/confirm", status_code=201)
def follow_folder(request: Request, owner: Owner, data: spec.FolderConfirm) -> ProjectDetail:
    state = request.app.state
    if not state.project_picker.acquire(blocking=False):
        raise AppError("project_picker_busy", "请先完成已打开的文件夹选择。", 409)
    try:
        tag = _selection_session(request, owner)
        item = state.project_selections.take(owner, tag, data)
        proof = item.recheck(state.config.paths.data)
        with writing(state.db) as db:
            with protect_credentials(recheck_owner(request, db, owner)):
                item.check()
                create = ProjectCreate(confirm=True, name=item.name, follow=True, verify_folder=True)
                return projects.create(db, owner, create, observation=proof)
    finally:
        state.project_picker.release()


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


@router.post("/recognize")
def recognize(
    request: Request, owner: Owner, data: hints_spec.RecognizeProjects
) -> hints_spec.ProjectHints:
    return project_hints.recognize(
        request.app.state,
        owner,
        data,
        lambda db: recheck_owner(request, db, owner),
        _selection_session(request, owner),
    )


@router.post("/import")
def import_projects(
    request: Request, owner: Owner, data: hints_spec.ProjectImportRequest
) -> hints_spec.ProjectImport:
    state = request.app.state
    if not state.project_picker.acquire(blocking=False):
        raise AppError("project_picker_busy", "请先完成当前项目核对。", 409)
    try:
        return project_import.commit(
            state,
            owner,
            data,
            lambda db: recheck_owner(request, db, owner),
            _selection_session(request, owner),
        )
    finally:
        state.project_picker.release()


@router.post("/contents")
def selected_contents(
    request: Request, owner: Owner, data: hints_spec.ProjectContentsRequest
) -> hints_spec.ProjectHints:
    state = request.app.state
    if not state.project_picker.acquire(blocking=False):
        raise AppError("project_picker_busy", "请先完成当前项目核对。", 409)
    try:
        return project_import.contents(
            state,
            owner,
            data,
            lambda db: recheck_owner(request, db, owner),
            _selection_session(request, owner),
        )
    finally:
        state.project_picker.release()


@router.post("/{key}/match")
def match(
    request: Request, owner: Owner, key: JobID, data: hints_spec.ProjectMatchRequest
) -> hints_spec.ProjectMatches:
    state = request.app.state
    with snapshot(state.db) as db:
        recheck_owner(request, db, owner)
        result = project_hints.match(db, owner, key, data)
    with state.db() as db:
        recheck_owner(request, db, owner)
        owned(db, ProjectRoot, owner, key, data.version)
        project_hints.recheck_selected(db, owner, data.selected)
    return result


@router.get("/daily")
def daily(request: Request, owner: Owner) -> daily_spec.Status:
    state = request.app.state
    with snapshot(state.db) as db:
        result = project_daily.listing(db, owner)
    with state.db() as db:
        recheck_owner(request, db, owner)
    return result


@router.post("/daily/group")
def set_daily_group(
    request: Request, owner: Owner, data: daily_spec.WorkspaceSchedules
) -> daily_spec.Status:
    state = request.app.state
    with writing(state.db) as db:
        recheck_owner(request, db, owner)
        result, changed = project_daily.schedule_group(db, owner, data, state.scheduler.clock())
        recheck_owner(request, db, owner)
    for key in changed:
        state.project_checks.cancel(owner, key)
    return result


@router.post("/{key}/daily")
def set_daily(
    request: Request, owner: Owner, key: JobID, data: daily_spec.Schedule
) -> daily_spec.Status:
    state = request.app.state
    with writing(state.db) as db:
        recheck_owner(request, db, owner)
        result = project_daily.schedule(db, owner, key, data, state.scheduler.clock())
        recheck_owner(request, db, owner)
    state.project_checks.cancel(owner, key)
    return result


@router.post("/{key}/add-candidates")
def add_candidates(request: Request, owner: Owner, key: JobID, data: spec.AddCandidates) -> spec.Index:
    return _verify_selected(request, owner, key, data, follow=False)


@router.post("/{key}/follow")
def follow_selected(
    request: Request, owner: Owner, key: JobID, data: spec.FollowSelected
) -> spec.Index:
    return _verify_selected(request, owner, key, data, follow=True)


def _verify_selected(request, owner, key, data, *, follow):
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
                service.add_candidates(db, owner, key, data, observations, follow=follow)
                if follow and data.daily_at is not None:
                    current = owned(db, ProjectRoot, owner, key)
                    service.schedule(db, current, True, state.scheduler.clock(), daily_at=data.daily_at)
                    db.flush()
                result = service.listing(db, owner)
                recheck_owner(request, db, owner)
                return result
