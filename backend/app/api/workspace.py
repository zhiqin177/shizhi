"""Authenticated controller. Mounted only by the local project acceptance application."""

from fastapi import APIRouter, Depends, Request
from starlette.concurrency import run_in_threadpool

from app.core.errors import AppError
from app.repositories import sessions
from app.schemas.contracts import Model
from app.schemas.portfolio import (
    MarkFinished,
    Portfolio,
    PortfolioChoice,
    PortfolioQuestion,
    PortfolioUpdate,
    Resume,
)
from app.schemas.workspace import (
    ActivityReply,
    Ask,
    Board,
    Choice,
    FieldSelection,
    Mode,
    Refresh,
    Reply,
    Scenario,
)
from app.services.workspace_proof import public_samples
from app.tools.documents import protect_credentials

COOKIE = "shizhi_project_26"


async def protect_local_values(request: Request):
    # Propagate local redaction to sync handlers without placing credentials in a request body.
    config = await run_in_threadpool(request.app.state.config.read)
    with protect_credentials(config):
        yield


router = APIRouter(prefix="/api/v1/workspace", dependencies=[Depends(protect_local_values)])


class Access(Model):
    ready: bool


def owner(request: Request):
    state = request.app.state
    return sessions.owner_for(state.db, request.cookies.get(COOKIE), state.config.read().invite)


@router.get("/access")
def status(request: Request) -> Access:
    try:
        return Access(ready=bool(owner(request)))
    except AppError:
        return Access(ready=False)


def decorate(request, person, board):
    if board.mode == "example":
        app = request.app.state
        with app.db() as db:
            board.model, board.examples = public_samples(db, person)
    return board


@router.get("/state")
def state(request: Request, mode: Mode = "current", person: str = Depends(owner)) -> Board:
    return decorate(request, person, request.app.state.register.state(person, mode))


@router.post("/refresh")
def refresh(request: Request, body: Refresh, person: str = Depends(owner)) -> Board:
    return decorate(request, person, request.app.state.register.refresh(person, body.mode))


@router.post("/scenario")
def scenario(request: Request, body: Scenario, person: str = Depends(owner)) -> Board:
    return decorate(request, person, request.app.state.register.scenario(person, body))


@router.post("/decide")
def action(request: Request, body: Choice, person: str = Depends(owner)) -> Board:
    return decorate(request, person, request.app.state.register.action(person, body))


@router.post("/review")
def pick(request: Request, body: FieldSelection, person: str = Depends(owner)) -> Board:
    return decorate(request, person, request.app.state.register.action(person, body, reviewing=True))


@router.post("/ask")
def ask(request: Request, body: Ask, person: str = Depends(owner)) -> ActivityReply | Reply:
    return request.app.state.register.ask(person, body)


@router.get("/portfolio")
def portfolio(request: Request, person: str = Depends(owner)) -> Portfolio:
    return request.app.state.catalog.index(person)


@router.post("/portfolio/update")
def update_catalog(request: Request, body: PortfolioUpdate, person: str = Depends(owner)) -> Portfolio:
    return request.app.state.catalog.update(person, body)


@router.post("/portfolio/select")
def select_entry(request: Request, body: PortfolioChoice, person: str = Depends(owner)) -> Portfolio:
    return request.app.state.catalog.choose(person, body)


@router.post("/portfolio/finish")
def finish_entry(request: Request, body: MarkFinished, person: str = Depends(owner)) -> Portfolio:
    return request.app.state.catalog.finish(person, body)


@router.post("/portfolio/resume")
def resume_entry(request: Request, body: Resume, person: str = Depends(owner)) -> Portfolio:
    return request.app.state.catalog.resume(person, body)


@router.post("/portfolio/clear")
def clear_list(request: Request, body: PortfolioUpdate, person: str = Depends(owner)) -> Portfolio:
    return request.app.state.catalog.clear(person, body)


@router.post("/portfolio/ask")
def ask_portfolio(request: Request, body: PortfolioQuestion, person: str = Depends(owner)) -> Reply:
    return request.app.state.catalog.ask(person, body)
