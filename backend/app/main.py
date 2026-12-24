import os
import re
import threading
from contextlib import asynccontextmanager, nullcontext

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.api.briefs import router as brief_router
from app.api.home import router as home_router
from app.api.insights import router as insights_router
from app.api.library import router as library_router
from app.api.routes import router
from app.core.config import BACKEND, OWNER, Config, Paths
from app.core.errors import AppError
from app.core.web import HEADERS, error, handle_errors
from app.models.library import now_ms
from app.repositories.database import database
from app.services import discovery
from app.services.agent import Agent
from app.services.desktop_entry import ENTRY_PATH
from app.services.organizer import InformationOrganizer
from app.services.scheduler import Scheduler
from app.tools.accounts import AccountMonitor
from app.tools.documents import MESSAGES, ReadIssue
from app.tools.installed import installed_applications


class LocalOnly(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        host = request.headers.get("host", "")
        if not request.client or request.client.host not in ("127.0.0.1", "::1"):
            return error(403, "local_only", "仅允许本机访问。")
        if not re.fullmatch(r"(?:127\.0\.0\.1|localhost)(?::[0-9]{1,5})?", host):
            return error(403, "invalid_host", "请从本机地址打开拾知。")
        if request.url.path == ENTRY_PATH:
            entry = getattr(request.app.state, "desktop_entry", None)
            if entry is None:
                return error(404, "not_found", "请从本机启动入口打开拾知。")
            try:
                return await entry.enter(request)
            except Exception:
                return error(503, "entry_unavailable", "本机暂时无法打开，请重新双击拾知。")
        origin = request.headers.get("origin")
        if (origin is not None and origin != f"http://{host}") or request.headers.get(
            "sec-fetch-site"
        ) == "cross-site":
            return error(403, "invalid_origin", "请从拾知本机页面发起请求。")
        if request.method not in ("GET", "HEAD"):
            if request.headers.get("x-shizhi-action") != "1":
                return error(403, "missing_action_header", "请求缺少操作标记。")
            if (
                request.headers.get("content-type", "").split(";")[0].lower().strip()
                != "application/json"
            ):
                return error(415, "json_only", "仅支持 JSON 请求。")
            # Require a bounded body; reject unbounded streaming requests to local settings.
            cap = 8192
            if request.method == "POST" and request.url.path == "/api/v1/discovery/connect":
                # Up to 12 explicit paths, including multi-byte characters.
                cap = 65_536
            elif request.method == "POST" and request.url.path == "/api/v1/library/import":
                cap = 7_010_000
            elif request.method == "PATCH" and re.fullmatch(
                r"/api/v1/library/[0-9a-f]{32}", request.url.path
            ):
                cap = 1_500_000
            elif request.method == "PUT" and re.fullmatch(
                r"/api/v1/bookmarks/[0-9a-f]{32}", request.url.path
            ):
                # A complete eight-step method and template can exceed 8192 bytes in UTF-8.
                cap = 24_576
            size = request.headers.get("content-length", "")
            if (
                "transfer-encoding" in request.headers
                or not re.fullmatch(r"[0-9]{1,7}", size)
                or int(size) > cap
            ):
                return error(413, "request_too_large", "请求体过大或长度不明。")
        if request.app.state.demonstration and request.method not in ("GET", "HEAD"):
            path = request.url.path.rstrip("/")
            if getattr(request.app.state, "simulated_collection", False) and path.startswith(
                "/api/v1/sources/"
            ):
                return error(403, "demo_only", "这里仅演示收集频率，不会修改实际来源或触发同步。")
            if path.startswith(
                (
                    "/api/v1/discovery",
                    "/api/v1/organizer",
                    "/api/v1/jobs",
                    "/api/v1/providers",
                    "/api/v1/settings",
                )
            ) or path in {
                "/api/v1/sources",
                "/api/v1/sources/pick",
                "/api/v1/library/import",
            }:
                return error(
                    403, "demo_only", "虚构体验中已关闭文件导入、新增来源、模型调用和配置变更。"
                )
        try:
            response = await call_next(request)
        except Exception:
            return error(500, "internal", "服务暂时无法处理，请稍后重试。")
        response.headers.update(HEADERS)
        return response


def create_app(
    paths: Paths | None = None,
    *,
    accounts=None,
    generate=None,
    demonstration=False,
    legacy_ui=True,
    clock=now_ms,
    reader=None,
    discoverer=None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(instance: FastAPI):
        config = Config(paths or Paths.local())
        with database(config.paths.data) as db:
            state = instance.state
            state.config, state.db = config, db
            state.demonstration = demonstration
            state.discoverer = None if demonstration else discoverer
            if state.discoverer:
                state.discovery_lock = threading.Lock()
                discovery.initialize(state, OWNER)
            state.accounts = accounts or AccountMonitor()
            state.agent = Agent(db, config, state.accounts, generate)
            try:
                state.organizer = InformationOrganizer(state.agent)
                state.scheduler = Scheduler(db, config, clock=clock)
                try:
                    with reader(state) if reader else nullcontext() as endpoint:
                        state.endpoint = endpoint
                        yield
                        state.endpoint = None
                finally:
                    state.scheduler.close()
            finally:
                state.agent.close()

    instance = FastAPI(
        title="拾知",
        version="1.0.0",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    instance.add_middleware(LocalOnly)

    handle_errors(instance)

    @instance.exception_handler(ReadIssue)
    async def read_error(_: Request, exc: ReadIssue):
        return error(413 if exc.code == "too_large" else 422, exc.code, MESSAGES[exc.code])

    instance.include_router(router)
    instance.include_router(library_router)
    instance.include_router(brief_router)
    instance.include_router(insights_router)
    instance.include_router(home_router)

    # Temporary stage-2 assets are only available to isolated regression
    # instances. Even the old application factory cannot expose them on the
    # personal installation.
    if not legacy_ui or (paths or Paths.local()).data.resolve() == (BACKEND.parent / "data").resolve():
        return instance

    @instance.get("/")
    def index():
        return FileResponse(BACKEND / "static/index.html", media_type="text/html")

    @instance.get("/assets/{name}")
    def assets(name: str):
        if name not in {
            "app.js",
            "style.css",
            "mark.svg",
            "library.js",
            "library.css",
            "briefs.js",
            "insights.js",
            "insights.css",
            "reading.js",
            "reading.css",
        }:
            raise AppError("not_found", "资源不存在。", 404)
        return FileResponse(BACKEND / "static" / name)

    return instance


app = create_app(
    legacy_ui=False,
    discoverer=installed_applications if "SHIZHI_INSTANCE_DIR" not in os.environ else None,
)
