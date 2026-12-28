from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi import Path as URLPath

from app.core.errors import AppError
from app.repositories import jobs, sessions
from app.repositories.audit import log
from app.schemas.contracts import (
    Accounts,
    ClearAPI,
    ConfirmJob,
    ErrorBody,
    Example,
    Health,
    JobList,
    JobView,
    Login,
    NewJob,
    SaveAPI,
    SessionInfo,
    SetMetered,
    SettingsView,
)
from app.tools.accounts import AccountMonitor

router = APIRouter(
    prefix="/api/v1",
    responses={
        code: {"model": ErrorBody} for code in (400, 401, 403, 404, 409, 413, 415, 422, 429, 500, 503)
    },
)


def browser_cookie(request: Request) -> str:
    if request.app.state.demonstration:
        return getattr(request.app.state, "demo_cookie", "shizhi_demo")
    return sessions.COOKIE


def logged_in(request: Request) -> str:
    state = request.app.state
    return sessions.owner_for(
        state.db, request.cookies.get(browser_cookie(request)), state.config.read().invite
    )


Owner = Annotated[str, Depends(logged_in)]
JobID = Annotated[str, URLPath(pattern=r"^[a-f0-9]{32}$")]


@router.get("/health")
def health() -> Health:
    return Health()


@router.post("/session")
def start_session(data: Login, request: Request, response: Response) -> SessionInfo:
    state = request.app.state
    token = sessions.login(state.db, data.invite_code.get_secret_value(), state.config.read().invite)
    response.set_cookie(
        browser_cookie(request),
        token,
        max_age=sessions.LIFETIME,
        httponly=True,
        samesite="strict",
        path="/api/v1",
    )
    return SessionInfo(authenticated=True)


@router.get("/session")
def read_session(owner: Owner) -> SessionInfo:
    return SessionInfo(authenticated=True)


@router.get("/session/status")
def session_status(request: Request) -> SessionInfo:
    """Anonymous boot check. Never return account metadata or change the session."""
    try:
        logged_in(request)
    except AppError as exc:
        if exc.code != "login_required":
            raise
        return SessionInfo(authenticated=False)
    return SessionInfo(authenticated=True)


@router.delete("/session")
def end_session(request: Request, response: Response, owner: Owner) -> SessionInfo:
    state = request.app.state
    sessions.logout(
        state.db, owner, request.cookies[browser_cookie(request)], state.config.read().invite
    )
    response.delete_cookie(browser_cookie(request), path="/api/v1", httponly=True, samesite="strict")
    return SessionInfo(authenticated=False)


@router.get("/settings")
def read_settings(request: Request, owner: Owner) -> SettingsView:
    return request.app.state.config.read().public


@router.put("/settings/metered")
def update_metered(data: SetMetered, request: Request, owner: Owner) -> SettingsView:
    if request.url.query:
        raise AppError("invalid_input", "按量授权不能附带其他参数。", 422)
    state = request.app.state
    result = state.config.set_metered(data)
    with state.db.begin() as db:
        log(db, owner, "metered_policy", "enabled" if result.metered_allowed else "disabled")
    return result


@router.put("/settings/api")
def update_api(data: SaveAPI, request: Request, owner: Owner) -> SettingsView:
    state = request.app.state
    result = state.config.update(data)
    with state.db.begin() as db:
        log(db, owner, "api_configure", "enabled" if result.enabled else "disabled")
    return result


@router.delete("/settings/api")
def clear_api(data: ClearAPI, request: Request, owner: Owner) -> SettingsView:
    state = request.app.state
    result = state.config.update(data)
    with state.db.begin() as db:
        log(db, owner, "api_clear", "ok")
    return result


@router.post("/providers/check")
def check_accounts(request: Request, owner: Owner) -> Accounts:
    state = request.app.state
    accounts: AccountMonitor = state.accounts
    result = accounts.refresh()
    with state.db.begin() as db:
        log(db, owner, "chatgpt_check", result.chatgpt.state)
        log(db, owner, "deepseek_check", result.deepseek.state)
    return result


@router.get("/materials")
def materials(owner: Owner) -> list[Example]:
    from app.services.permissions import example_list

    return example_list()


@router.post("/jobs", status_code=201)
def preview(data: NewJob, request: Request, owner: Owner) -> JobView:
    return request.app.state.agent.create(owner, data)


@router.get("/jobs")
def recent(request: Request, owner: Owner, limit: Annotated[int, Query(ge=1, le=15)] = 15) -> JobList:
    state = request.app.state
    return JobList(jobs=[state.agent.display(row) for row in jobs.latest(state.db, owner, limit)])


@router.get("/jobs/{uid}")
def read_job(uid: JobID, request: Request, owner: Owner) -> JobView:
    state = request.app.state
    return state.agent.display(jobs.get(state.db, owner, uid))


@router.post("/jobs/{uid}/confirm", status_code=202)
def confirm(uid: JobID, data: ConfirmJob, request: Request, owner: Owner) -> JobView:
    return request.app.state.agent.confirm(owner, uid, data)
