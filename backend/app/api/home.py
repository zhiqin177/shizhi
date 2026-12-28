"""Owner-only desk API. Neither the phone reader nor the chat model gets application routes."""

from datetime import date

from fastapi import APIRouter, Depends, Request

from app.api.library import protect
from app.api.routes import JobID, Owner, browser_cookie
from app.core.errors import AppError
from app.schemas.contracts import Confirmation, ErrorBody
from app.schemas.home import Home
from app.schemas.organizer import DailyPreview, DailyRun, Latest, Preview, RunView, Trial, Verdict
from app.services.home import home, trial
from app.services.phones import snapshot
from app.tools.daily import local

router = APIRouter(
    prefix="/api/v1",
    dependencies=[Depends(protect)],
    responses={
        code: {"model": ErrorBody} for code in (400, 401, 403, 404, 409, 413, 415, 422, 429, 500, 503)
    },
)


@router.get("/home")
def desk(request: Request, owner: Owner, day: date | None = None) -> Home:
    state = request.app.state
    now = state.scheduler.clock()
    if day and (day.year < 1970 or day > local(now).date()):
        raise AppError("invalid_day", "请选择有效的历史日期。", 422)
    with snapshot(state.db) as db:
        return home(db, owner, now, demonstration=state.demonstration, selected=day)


@router.post("/home/check")
def check(data: Trial, owner: Owner) -> Verdict:
    return trial(data)


@router.post("/organizer/preview")
def prepare(data: Preview, request: Request, owner: Owner) -> RunView:
    return request.app.state.organizer.preview(owner, data)


@router.post("/organizer/{key}/confirm", status_code=202)
def submit(key: JobID, data: Confirmation, request: Request, owner: Owner) -> RunView:
    return request.app.state.organizer.confirm(owner, key, data)


@router.get("/organizer/{key}")
def read(key: JobID, request: Request, owner: Owner) -> RunView:
    return request.app.state.organizer.get(owner, key)


def desktop(request: Request):
    headers = request.headers
    if (
        request.app.state.demonstration
        or request.url.query
        or len(headers.getlist("host")) != 1
        or headers.get("sec-fetch-site", "same-origin") != "same-origin"
        or headers.getlist("origin") not in ([], ["http://" + headers.get("host", "")])
        or (request.method == "POST" and "origin" not in headers)
    ):
        raise AppError("permission_denied", "请从本机正式阅读页操作。", 403)


daily = APIRouter(prefix="/home/organizer", dependencies=[Depends(desktop)])


@daily.post("/preview")
def daily_preview(data: DailyPreview, request: Request, owner: Owner) -> DailyRun:
    return request.app.state.organizer.preview(owner, data)


@daily.get("/latest")
def daily_latest(request: Request, owner: Owner) -> Latest:
    return Latest(latest=request.app.state.organizer.latest_daily(owner))


@daily.get("/{key}")
def daily_result(key: JobID, request: Request, owner: Owner) -> DailyRun:
    return request.app.state.organizer.get(owner, key, daily=True)


@daily.post("/{key}/confirm", status_code=202)
def daily_confirm(key: JobID, data: Confirmation, request: Request, owner: Owner) -> DailyRun:
    return request.app.state.organizer.confirm(
        owner, key, data, daily=True, session=request.cookies.get(browser_cookie(request))
    )


router.include_router(daily)
