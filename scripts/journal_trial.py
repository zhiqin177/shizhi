"""Time-bounded formal phone trial. Forward the isolated formal reader only."""

import argparse
import sys
import tempfile
import time
from pathlib import Path

# Resolve the sibling backend even when this is the first script imported.
_BACKEND = str(Path(__file__).resolve().parents[1] / "backend")
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)

from app.core.errors import AppError
from demo_journal import application, prepare
from desk_host import ensure_build, web_server
from phone_trial import Trial, local_desktop, progress
from playwright.sync_api import Error as BrowserError
from playwright.sync_api import sync_playwright
from relay import stop
from sqlalchemy.exc import SQLAlchemyError

CHROME = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")


def accompany(app, config, url, trial):
    with (
        sync_playwright() as driver,
        driver.chromium.launch(
            headless=False, channel="chrome" if CHROME.exists() else None
        ) as browser,
    ):
        page = browser.new_page(viewport={"width": 1250, "height": 870}, locale="zh-CN")

        def guard(route):
            if not route.request.url.startswith(url + "/"):
                route.abort()
                return
            route.continue_()

        page.context.route("**/*", guard)
        page.goto(url + "/login")
        page.get_by_text("本机服务已连接").wait_for(timeout=12000)
        page.locator("#invitation").fill(config.read().invite)
        page.get_by_role("button", name="进入拾知").click()
        page.locator("#today").wait_for(timeout=12000)
        page.goto(url + "/devices")
        page.get_by_text("生成配对二维码", exact=True).wait_for(timeout=10000)
        page.bring_to_front()
        print(
            "独立虚构体验已打开。请在电脑点「生成配对二维码」。关闭窗口立即停止。",
            flush=True,
        )
        old = None
        start = progress(app)
        while trial.process.poll() is None and time.time() < trial.deadline - 5:
            if page.is_closed() or not browser.is_connected():
                break
            current = progress(app)
            if current[:3] != start[:3]:
                raise RuntimeError("体验中出现意外的采集、出刊或模型任务。")
            if current != old:
                old = current
                print(
                    "期次、同步、模型任务、待配对、已配对、已撤销、待核对",
                    current,
                    flush=True,
                )
            page.wait_for_timeout(900)


def run(*, pinggy_only=False):
    ensure_build()
    with tempfile.TemporaryDirectory(prefix="shizhi-formal-trial-") as folder:
        config = prepare(Path(folder).resolve())
        trial = Trial(formal=True, pinggy_only=pinggy_only)
        app = application(config, trial.connect)
        try:
            with local_desktop(app) as api:
                if not trial.process or trial.failure:
                    print(trial.failure or "连接未建立。", flush=True)
                    return 1
                with web_server(api, demo=True) as (url, _):
                    accompany(app, config, url, trial)
        except BrowserError:
            print("电脑体验窗口未能保持打开，本次已经停止。", flush=True)
            return 1
        finally:
            if trial.process:
                stop(trial.process)
    return 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--confirmed-fiction-only", action="store_true")
    parser.add_argument(
        "--pinggy-only", action="store_true", help="仅限已获本轮授权的免费 Pinggy"
    )
    flags = parser.parse_args()
    if not flags.confirmed_fiction_only:
        print("需要本轮临时中继授权。本次未联网。")
        return 2
    try:
        return run(pinggy_only=flags.pinggy_only)
    except KeyboardInterrupt:
        return 0
    except (AppError, BrowserError, OSError, RuntimeError, SQLAlchemyError, ValueError):
        print("无法完成隔离体验，已停止。")
        return 1
    finally:
        print("已停止本次临时阅读服务。请以手机实际阅读和撤销结果为准。", flush=True)
