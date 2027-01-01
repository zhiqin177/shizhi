"""Native picker boundary. Never hold the database writer while a dialog is open."""

from fastapi import Request

from app.api.routes import browser_cookie
from app.core.errors import AppError
from app.models.library import Project
from app.repositories import sessions
from app.repositories.owned import owned
from app.services.projects import folder_required
from app.tools import project_folder
from app.tools.documents import protect_credentials


def recheck_owner(request, db, owner):
    config = request.app.state.config.read()
    token = request.cookies.get(browser_cookie(request))
    if sessions.active_owner(db, token, config.invite) != owner:
        raise AppError("login_required", "请先登录。", 401)
    return config


def selection_session(request: Request, owner: str):
    with request.app.state.db() as db:
        config = recheck_owner(request, db, owner)
    return sessions.digest(request.cookies[browser_cookie(request)], config.invite)


def choose(request: Request, owner: str, key=None, version=None) -> project_folder.Observation:
    state = request.app.state
    if request.query_params:
        raise AppError("invalid_input", "无需填写路径。", 422)

    def preflight():
        with state.db() as db:
            if state.demonstration or not folder_required(db):
                raise AppError("restricted_mode", "请在本机正式版核验。", 403)
            config = recheck_owner(request, db, owner)
            if key:
                owned(db, Project, owner, key, version)
            return config

    if not state.project_picker.acquire(blocking=False):
        raise AppError("project_picker_busy", "请先完成已打开的文件夹选择。", 422)
    try:
        preflight()
        selection = project_folder.select_folder()
        # Logout or a concurrent change while choosing cancels even the scan.
        with protect_credentials(preflight()):
            return project_folder.inspect_selected(selection, state.config.paths.data)
    finally:
        state.project_picker.release()
