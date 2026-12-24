"""A separate, loopback-only fixture application. Never mount trial endpoints on the personal API."""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.responses import FileResponse

from app.core.config import BACKEND
from app.core.errors import AppError
from app.core.web import handle_errors
from app.main import LocalOnly

from .conversation import Decision, Reply, Talk, TrialState, Undo, decide, state, talk, undo
from .materials import PAPERS
from .model import Consent, Example, ReadingAgent, TrialView
from .storage import AGE, COOKIE, ROOT, open_instance, profile

ASSETS = BACKEND / "static/reading"


def application(root: Path = ROOT, *, live=False):
    @asynccontextmanager
    async def lifespan(instance):
        with open_instance(root) as (cfg, db):
            instance.state.config = cfg
            instance.state.db = db
            instance.state.demo = ReadingAgent(db, cfg, live=live)
            try:
                yield
            finally:
                instance.state.demo.close()

    app = FastAPI(
        title="拾知 · 伴读试读",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
        redirect_slashes=False,
    )
    app.state.demonstration = True
    app.add_middleware(LocalOnly)
    handle_errors(app)

    def owner(request: Request):
        return profile(app.state, request.cookies.get(COOKIE))[0]

    user = Depends(owner)

    @app.get("/trial/health")
    def check():
        return {"name": "shizhi-reading-25"}

    @app.get("/trial/state")
    def snapshot(person: str = user) -> TrialState:
        with app.state.db() as db:
            return state(db, person, live)

    @app.post("/trial/source")
    def source(body: Decision, person: str = user) -> TrialState:
        return decide(app.state.db, person, body, live)

    @app.post("/trial/talk")
    def message(body: Talk, person: str = user) -> Reply:
        return talk(app.state.db, person, body)

    @app.post("/trial/undo")
    def remove(body: Undo, person: str = user) -> TrialState:
        return undo(app.state.db, person, body, live)

    @app.post("/trial/preview")
    def preview(body: Example, person: str = user) -> TrialView:
        return app.state.demo.preview(person, body)

    @app.post("/trial/confirm")
    def confirm(body: Consent, person: str = user) -> TrialView:
        return app.state.demo.confirm(person, body)

    @app.get("/trial/jobs/{key}")
    def lookup(key: str, person: str = user) -> TrialView:
        return app.state.demo.lookup(person, key)

    @app.get("/reader-assets/{name}")
    def asset(name: str):
        if name in {"logo.svg", "hills.svg"}:
            return FileResponse(BACKEND / "static/home" / name)
        if name not in {"reader.css", "reader.js", "icons.svg"}:
            raise AppError("not_found", "没有这个试读资源。", 404)
        return FileResponse(ASSETS / name)

    @app.get("/")
    @app.get("/phone")
    @app.get("/notes")
    @app.get("/sources")
    @app.get("/phone/notes")
    @app.get("/phone/sources")
    @app.get("/story/{slug}")
    @app.get("/phone/story/{slug}")
    def index(request: Request):
        slug = request.path_params.get("slug")
        if slug and slug not in PAPERS:
            raise AppError("unknown_article", "找不到这篇试读文章。", 404)
        _, value = profile(app.state, request.cookies.get(COOKIE), create=True)
        resp = FileResponse(ASSETS / "index.html", media_type="text/html")
        if value:
            resp.set_cookie(COOKIE, value, httponly=True, max_age=AGE, samesite="strict", path="/")
        return resp

    return app
