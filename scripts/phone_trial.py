"""One explicitly authorized, disposable phone test. No personal DB, browser profile or settings."""

import socket
import sys
import tempfile
import threading
import time
from contextlib import ExitStack, contextmanager
from datetime import datetime
from pathlib import Path

# Resolve the sibling backend even when this is the first script imported.
_BACKEND = str(Path(__file__).resolve().parents[1] / "backend")
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)

import uvicorn
from app.models.briefs import Issue, PairGrant, Phone
from app.models.library import SyncRun
from app.models.tables import Job
from app.services.research import SHANGHAI
from demo_briefs import demo_app, prepare, recent_noon
from playwright.sync_api import Error as BrowserError
from playwright.sync_api import sync_playwright
from reader_host import listener, run_reader
from relay import PROVIDERS, TRIAL_SECONDS, Unavailable, check_external, transport
from sqlalchemy import func, select


class Trial:
    def __init__(self, *, formal=False, pinggy_only=False):
        self.formal = formal
        self.hosts = ("free.pinggy.io",) if pinggy_only else PROVIDERS
        self.process = None
        self.deadline = None
        self.failure = ""

    @contextmanager
    def connect(self, state):
        if not state.demonstration:
            raise RuntimeError("仅限虚构体验。")
        self.deadline = time.time() + TRIAL_SECONDS
        for host in self.hosts:
            try:
                with ExitStack() as stack:
                    sock = stack.enter_context(listener())
                    origin, process = stack.enter_context(
                        transport(host, sock, self.deadline)
                    )
                    endpoint = stack.enter_context(
                        run_reader(state, sock, "relay", origin, formal=self.formal)
                    )
                    check_external(origin, process)
                    self.process = process
                    print(
                        "HTTPS 阅读入口已核对。中继服务",
                        host,
                        "最迟关闭时间",
                        datetime.fromtimestamp(self.deadline, SHANGHAI).strftime(
                            "%H:%M:%S"
                        ),
                        flush=True,
                    )
                    yield endpoint
                    return
            except (Unavailable, OSError) as exc:
                if self.process is not None:
                    raise
                reason = str(exc) if isinstance(exc, Unavailable) else "本机连接未就绪"
                print(host, reason, "已关闭本次连接。", flush=True)
        self.failure = "获准的中继线路未能建立可核验的 HTTPS 阅读地址，已停。"
        yield None


@contextmanager
def local_desktop(app):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        origin = f"http://127.0.0.1:{sock.getsockname()[1]}"
        server = uvicorn.Server(
            uvicorn.Config(
                app,
                proxy_headers=False,
                access_log=False,
                log_level="warning",
                ws="none",
                timeout_graceful_shutdown=4,
            )
        )
        thread = threading.Thread(
            target=server.run, kwargs={"sockets": [sock]}, daemon=True
        )
        thread.start()
        try:
            until = time.monotonic() + 105
            while not server.started:
                if not thread.is_alive() or time.monotonic() > until:
                    raise RuntimeError("体验入口启动失败。")
                time.sleep(0.1)
            yield origin
        finally:
            server.should_exit = True
            thread.join(timeout=10)


def progress(app):
    with app.state.db() as db:
        return tuple(
            db.scalar(select(func.count()).select_from(model))
            for model in (Issue, SyncRun, Job, PairGrant, Phone)
        ) + (
            db.scalar(
                select(func.count())
                .select_from(Phone)
                .where(Phone.revoked_at.is_not(None))
            ),
            db.scalar(
                select(func.count())
                .select_from(PairGrant)
                .where(PairGrant.proof.is_not(None))
            ),
        )


def supervise(app, config, origin, trial):
    # A temporary Playwright browser keeps the user's actual browser and clipboard untouched.
    with sync_playwright() as p, p.chromium.launch(headless=False) as browser:
        page = browser.new_page(viewport={"width": 1180, "height": 860}, locale="zh-CN")
        page.route(
            "**/*",
            lambda route: (
                route.continue_()
                if route.request.url.startswith(origin + "/")
                else route.abort()
            ),
        )
        page.goto(origin + "/#briefs")
        page.locator("#invite").fill(config.read().invite)
        page.locator("#login-form button").click()
        page.get_by_text("生成配对二维码", exact=True).wait_for(timeout=9000)
        page.bring_to_front()
        print(
            "虚构体验窗口已打开。请在电脑上点击「生成配对二维码」。关闭本窗口立即结束中继。",
            flush=True,
        )
        last = None
        while trial.process.poll() is None and time.time() < trial.deadline - 5:
            if page.is_closed() or not browser.is_connected():
                return
            current = progress(app)
            if current != last:
                print(
                    "期次、同步、模型任务、待配对、已配对、已撤销、待核对",
                    current,
                    flush=True,
                )
                last = current
            page.wait_for_timeout(900)


def run_trial():
    with tempfile.TemporaryDirectory(prefix="shizhi-cellular-") as folder:
        noon = recent_noon()
        config = prepare(Path(folder).resolve(), noon)
        trial = Trial()
        app = demo_app(config, noon, trial.connect)
        try:
            with local_desktop(app) as origin:
                if not trial.process or trial.failure:
                    print(trial.failure or "连接未建立。", flush=True)
                    return 1
                supervise(app, config, origin, trial)
        except BrowserError:
            print("体验窗口未启动或已关闭。", flush=True)
        finally:
            if trial.process and trial.process.poll() is None:
                from relay import stop

                stop(trial.process)
            print("本次虚构体验已停止。未保留中继和示例数据库。", flush=True)
    return 0
