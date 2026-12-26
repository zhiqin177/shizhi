"""Local check of a single approved checkout. No settings, shell, raw files, sync or phone routes."""

import os
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, HTMLResponse
from sqlalchemy import update

from app.api.workspace import COOKIE, router
from app.core.config import BACKEND, Config, Paths
from app.core.errors import AppError
from app.core.web import HEADERS, handle_errors
from app.main import LocalOnly
from app.models.library import now_ms
from app.models.workspace import CaptureBase, ExampleRun
from app.repositories.database import database
from app.repositories.owned import writing
from app.schemas.contracts import Model
from app.services.desktop_entry import DesktopEntry
from app.services.portfolio import Catalog
from app.services.workspace import Register
from workspace_trial.desk import router as desk
from workspace_trial.longform import router as longform

ROOT = BACKEND.parent / "data/workspace-2-6"
STATIC = BACKEND / "static/workspace"
MARK = "shizhi-project-check-v1"


class Entry(DesktopEntry):
    demo_cookie = COOKIE
    start_at = "/today"

    async def enter(self, request):
        response = await super().enter(request)
        if response.status_code != 303:
            return response
        # A direct redirect would carry the local file's cross-site navigation to the
        # application socket. Finish the form here. Navigate afresh from the local origin.
        path = self.start_at if "set-cookie" in response.headers else "/login"
        page = HTMLResponse(
            '<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
            f'<meta http-equiv="refresh" content="0;url={self.desktop}{path}">'
            "<title>拾知</title>"
            f'<a href="{self.desktop}{path}">进入项目核对</a></html>',
            headers=HEADERS,
        )
        if "set-cookie" in response.headers:
            page.headers["set-cookie"] = response.headers["set-cookie"]
        return page


class Health(Model):
    name: str = "shizhi-workspace-26"


def prepare(root: Path):
    if "SHIZHI_INSTANCE_DIR" in os.environ:
        raise RuntimeError("验收服务不接受个人库位置。")
    root = root.absolute()
    if root in (BACKEND, BACKEND.parent, BACKEND.parent / "data"):
        raise RuntimeError("验收库需要单独的位置。")
    marker, env, data = root / "trial-id", root / ".env", root / "data"
    for item in (
        BACKEND.parent / "data",
        root,
        marker,
        env,
        data,
        data / "service.lock",
        data / "shizhi.sqlite3",
        data / "shizhi.sqlite3-wal",
        data / "shizhi.sqlite3-shm",
        data / ".desktop-active",
    ):
        if item.is_symlink() or (item.is_file() and item.stat().st_nlink != 1):
            raise RuntimeError("验收库含不可用链接。")
    root.mkdir(parents=True, mode=0o700, exist_ok=True)
    if root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o022:
        raise RuntimeError("请从自己的验收目录打开。")
    if marker.exists():
        if marker.read_text(encoding="utf8") != MARK:
            raise RuntimeError("验收库标记不匹配。")
    else:
        if any(root.iterdir()):
            raise RuntimeError("不能使用已有目录。")
        with marker.open("x", encoding="utf8") as file:
            file.write(MARK)
    config = Config(Paths(data, env))
    cfg = config.read()
    if cfg.api_key or cfg.public.has_key or cfg.public.enabled or cfg.public.metered_allowed:
        raise RuntimeError("独立核对不接受按量模型设置。")
    return config


@contextmanager
def instance(root):
    config = prepare(root)
    with database(config.paths.data) as db:
        CaptureBase.metadata.create_all(db.kw["bind"])
        with writing(db) as session:
            session.execute(
                update(ExampleRun)
                .where(ExampleRun.state.in_(("queued", "running")))
                .values(state="fallback", ended_at=now_ms())
            )
        yield config, db


def blank():
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False)
    app.state.demonstration = True
    app.add_middleware(LocalOnly)
    handle_errors(app)
    return app


def gate(main):
    login = blank()
    login.state.config = main.state.config
    login.state.db = main.state.db
    return login


def application(source, root=ROOT, *, catalog_reader=None):
    @asynccontextmanager
    async def lifespan(app):
        with instance(root) as (config, db):
            app.state.config = config
            app.state.db = db
            app.state.register = Register(db, source)
            app.state.catalog = (
                Catalog(db, source, catalog_reader) if catalog_reader else Catalog(db, source)
            )
            yield

    app = blank()
    app.router.lifespan_context = lifespan
    app.include_router(router)
    app.include_router(desk)
    app.include_router(longform)

    @app.get("/desk")
    def reading():
        return FileResponse(STATIC / "desk.html", media_type="text/html")

    @app.get("/project-check/health")
    def health() -> Health:
        return Health()

    @app.get("/")
    @app.get("/today")
    @app.get("/example")
    @app.get("/login")
    def home():
        return FileResponse(STATIC / "index.html", media_type="text/html")

    @app.get("/project-assets/{name}")
    def asset(name: str):
        if name in {"hills.svg", "logo.svg"}:
            return FileResponse(BACKEND / "static/home" / name)
        if name == "icons.svg":
            return FileResponse(BACKEND / "static/reading/icons.svg")
        if name not in {
            "workspace.css",
            "workspace.js",
            "portfolio.css",
            "portfolio.js",
            "desk.css",
            "desk.js",
        }:
            raise AppError("not_found", "没有这个项目资源。", 404)
        return FileResponse(STATIC / name)

    return app
