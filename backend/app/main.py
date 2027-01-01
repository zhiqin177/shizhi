import os
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, nullcontext

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.api.app_profiles import router as app_profiles_router
from app.api.ask_review import router as ask_review_router
from app.api.briefs import router as brief_router
from app.api.companion import router as companion_router
from app.api.composer import router as composer_router
from app.api.figure_text import router as figure_text_router
from app.api.home import router as home_router
from app.api.insights import router as insights_router
from app.api.library import router as library_router
from app.api.model_choices import router as model_choices_router
from app.api.model_hub import router as model_hub_router
from app.api.phone_scope import router as phone_scope_router
from app.api.project_index import router as project_index_router
from app.api.project_purpose import router as project_purpose_router
from app.api.qwen_voice import router as qwen_router
from app.api.reading import router as reading_router
from app.api.reading_feed import router as reading_feed_router
from app.api.reading_index import router as reading_index_router
from app.api.reading_notes import router as reading_notes_router
from app.api.reading_space import router as reading_space_router
from app.api.routes import router
from app.api.skill_authoring import router as skill_authoring_router
from app.api.skill_drafts import router as skill_drafts_router
from app.api.skill_receiving import router as skill_receiving_router
from app.api.skill_tasks import router as skill_router
from app.api.topic_review import router as topic_review_router
from app.api.voice import router as voice_router
from app.api.voice_input import router as voice_input_router
from app.core.config import BACKEND, OWNER, Config, Paths
from app.core.errors import AppError
from app.core.web import HEADERS, error, handle_errors
from app.models.library import now_ms, uid
from app.repositories.database import database
from app.services import discovery, skill_authoring
from app.services.agent import Agent
from app.services.composer_files import Attachments
from app.services.desktop_entry import ENTRY_PATH
from app.services.organizer import InformationOrganizer
from app.services.project_checks import Checks
from app.services.project_offers import Offers
from app.services.project_selection import Selections
from app.services.qwen_voice import Turns
from app.services.scheduler import Scheduler
from app.tools.accounts import AccountMonitor
from app.tools.documents import MESSAGES, ReadIssue
from app.tools.installed import installed_applications
from app.tools.voice import MacSpeech


def _sample_operation(method: str, path: str) -> bool:
    """Only local demo reads and edits against the temporary example database."""
    if method == "POST":
        return path in {
            "/api/v1/reading/feed",
            "/api/v1/reading/feed/detail",
            "/api/v1/reading/feed/days",
            "/api/v1/reading/history",
            "/api/v1/reading/history/locate",
        } or bool(re.fullmatch(r"/api/v1/reading/projects/[0-9a-f]{32}/(decision|timeline)", path))
    return method == "PUT" and bool(re.fullmatch(r"/api/v1/reading/projects/[0-9a-f]{32}/intro", path))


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
            if request.method == "PUT" and request.url.path == "/api/v1/settings/model-hub/service":
                cap = 16_384
            if request.method == "POST" and request.url.path in (
                "/api/v1/reading/voice/transcribe",
                "/api/v1/reading/voice/input",
                "/api/v1/reading/voice/qwen/preview",
            ):
                cap = 854000
            elif request.method == "POST" and request.url.path in (
                "/api/v1/reading/pins/vision/preview",
                "/api/v1/reading/pins/vision/confirm",
            ):
                cap = 3 * 1024 * 1024
            elif request.method == "POST" and request.url.path in (
                "/api/v1/discovery/connect",
                "/api/v1/collection/preview",
                "/api/v1/settings/source-schedules",
            ):
                # Explicit discovery paths, collection previews or versioned schedule decisions.
                cap = 65_536
            elif request.method == "PUT" and re.fullmatch(
                r"/api/v1/discovery/profiles/[0-9a-f]{32}/schedule", request.url.path
            ):
                cap = 65_536
            elif request.method == "POST" and request.url.path == "/api/v1/workspace/desk/blog":
                cap = 1_500_000
            elif request.method == "POST" and request.url.path == "/api/v1/workspace/desk/receive":
                cap = 500_000
            elif request.method == "POST" and re.fullmatch(
                r"/api/v1/skill-tasks/[0-9a-f]{32}/parts", request.url.path
            ):
                cap = 500_000
            elif request.method == "POST" and re.fullmatch(
                r"/api/v1/reading/pins/[0-9a-f]{32}/figures", request.url.path
            ):
                cap = 3_000_000
            elif request.method == "POST" and request.url.path in (
                "/api/v1/library/import",
                "/api/v1/reading/companion/input/file",
            ):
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
            if path.startswith("/api/v1/reading") and not _sample_operation(request.method, path):
                return error(403, "demo_only", "虚构体验仅支持查阅示例与核对示例项目。")
            if path.startswith(
                (
                    "/api/v1/discovery",
                    "/api/v1/organizer",
                    "/api/v1/skill",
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
    companion_selector=None,
    companion_allowlist: frozenset[str] = frozenset(),
    skill_writer=None,
    skill_receivers=(),
    ask_selector=None,
    ask_allowlist: frozenset[str] = frozenset(),
    topic_selector=None,
    topic_allowlist: frozenset[str] = frozenset(),
    translation_selector=None,
    translation_allowlist: frozenset[str] = frozenset(),
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(instance: FastAPI):
        config = Config(paths or Paths.local())
        with database(config.paths.data) as db:
            state = instance.state
            state.config, state.db = config, db
            state.demonstration = demonstration
            state.project_picker = threading.Lock()
            state.project_selections = Selections()
            state.project_offers = Offers()
            db.configure(
                info={
                    "project_folder_required": not legacy_ui
                    or config.paths.data.resolve() == (BACKEND.parent / "data").resolve()
                }
            )
            state.mac_speech = MacSpeech()
            state.qwen_turns = Turns()
            state.voice_input_lock = threading.Lock()
            state.hub_tickets = {}
            state.composer_upload = threading.BoundedSemaphore(2)
            state.composer_files = Attachments()
            # Explicit, isolated development instances only. No client may enable dispatch.
            isolated = (
                paths is not None
                and not demonstration
                and paths.data.resolve()
                not in {Paths.local().data.resolve(), (BACKEND.parent / "data").resolve()}
            )
            state.companion_selector = companion_selector if isolated else None
            state.companion_allowlist = frozenset(companion_allowlist) if isolated else frozenset()
            state.translation_selector = translation_selector if isolated else None
            state.translation_allowlist = frozenset(translation_allowlist) if isolated else frozenset()
            state.skill_receivers = tuple(skill_receivers) if isolated else ()
            state.skill_writer = skill_writer if isolated else None
            state.ask_selector = ask_selector if isolated else None
            state.ask_allowlist = frozenset(ask_allowlist) if isolated else frozenset()
            state.ask_instance = uid()
            state.ask_capacity = threading.BoundedSemaphore(2)
            state.ask_workers = ThreadPoolExecutor(max_workers=2, thread_name_prefix="ask-review")
            state.topic_selector = topic_selector if isolated else None
            state.topic_allowlist = frozenset(topic_allowlist) if isolated else frozenset()
            state.topic_instance = uid()
            state.topic_capacity = threading.BoundedSemaphore(2)
            state.topic_workers = ThreadPoolExecutor(max_workers=2, thread_name_prefix="topic-review")
            state.translation_instance = uid()
            state.translation_capacity = threading.BoundedSemaphore(2)
            state.translation_workers = ThreadPoolExecutor(
                max_workers=2, thread_name_prefix="translation"
            )
            state.discoverer = None if demonstration else discoverer
            if state.discoverer:
                state.discovery_lock = threading.Lock()
                discovery.initialize(state, OWNER)
            state.accounts = accounts or AccountMonitor()
            # One-use receipts and transient results for both Skill and project purpose drafts.
            skill_authoring.startup(state)
            state.agent = Agent(db, config, state.accounts, generate)
            try:
                state.organizer = InformationOrganizer(state.agent)
                state.project_checks = Checks(db, config, clock)
                state.scheduler = Scheduler(
                    db,
                    config,
                    clock=clock,
                    projects_due=state.project_checks.due if not (demonstration or legacy_ui) else None,
                )
                try:
                    with reader(state) if reader else nullcontext() as endpoint:
                        state.endpoint = endpoint
                        yield
                        state.endpoint = None
                finally:
                    state.scheduler.close()
            finally:
                state.project_selections.close()
                state.project_offers.close()
                state.ask_selector = None
                state.ask_workers.shutdown(wait=True, cancel_futures=True)
                state.topic_selector = None
                state.topic_workers.shutdown(wait=True, cancel_futures=True)
                state.translation_selector = None
                state.translation_workers.shutdown(wait=True, cancel_futures=True)
                state.composer_files.close()
                state.qwen_turns.close()
                state.mac_speech.close()
                state.agent.close()

    instance = FastAPI(
        title="拾知",
        version="2.0.0+rc12",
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
    instance.include_router(app_profiles_router)
    instance.include_router(ask_review_router)
    instance.include_router(topic_review_router)
    instance.include_router(brief_router)
    instance.include_router(insights_router)
    instance.include_router(skill_authoring_router)
    instance.include_router(skill_drafts_router)
    instance.include_router(skill_router)
    instance.include_router(model_choices_router)
    instance.include_router(model_hub_router)
    instance.include_router(figure_text_router)
    instance.include_router(skill_receiving_router)
    instance.include_router(phone_scope_router)
    instance.include_router(reading_router)
    instance.include_router(reading_feed_router)
    instance.include_router(reading_index_router)
    instance.include_router(project_index_router)
    instance.include_router(project_purpose_router)
    instance.include_router(reading_space_router)
    instance.include_router(voice_router)
    instance.include_router(qwen_router)
    instance.include_router(voice_input_router)
    instance.include_router(composer_router)
    instance.include_router(reading_notes_router)
    instance.include_router(companion_router)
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
