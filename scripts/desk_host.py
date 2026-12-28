"""Run the signed-in desktop and its private API together, on loopback only."""

import os
import select
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path

import httpx
import uvicorn
from local_runtime import BUNDLE, LaunchError, complete, contents, runtime

FRONTEND = Path(__file__).resolve().parents[1] / "frontend"
HOST = "127.0.0.1"
PORT = 8423


def ensure_build():
    if not shutil.which("node"):
        raise LaunchError("未找到 Node.js。请按拾知说明准备 Node.js 26 后再打开。")
    version = subprocess.check_output(
        ["node", "-p", "process.versions.node.split('.')[0]"], timeout=5
    )
    if not version.strip().isdigit() or int(version) < 26:
        raise LaunchError(
            "当前 Node.js 版本过低。请按拾知说明准备 Node.js 26 后再打开。"
        )
    if (FRONTEND / BUNDLE).exists() or not (FRONTEND / "package.json").is_file():
        contents(FRONTEND)
        if not complete(FRONTEND):
            raise LaunchError("本机包文件缺失。请将原压缩包重新解压到新文件夹。")
        return
    if not shutil.which("npm"):
        raise LaunchError("未找到 npm。请按拾知 README 准备 Node.js 26 后再打开。")
    env = {**os.environ, "NEXT_TELEMETRY_DISABLED": "1"}
    if not (FRONTEND / "node_modules/.bin/next").is_file():
        subprocess.run(
            ["npm", "ci", "--include=dev"], cwd=FRONTEND, env=env, check=True
        )
    sources = (
        "app/**/*",
        "components/**/*",
        "lib/**/*",
        "phone/**/*",
        "public/**/*",
        "package.json",
        "vite.reader.mts",
        "proxy.ts",
        "next.config.ts",
        "postcss.config.mjs",
        "tsconfig.json",
        "package-lock.json",
        "prepare-local.mjs",
    )
    if complete(FRONTEND):
        built = (FRONTEND / ".next/BUILD_ID").stat().st_mtime_ns
        if not any(
            f.is_file() and f.stat().st_mtime_ns > built
            for g in sources
            for f in FRONTEND.glob(g)
        ):
            return
    print("正在准备拾知页面，请稍候。", flush=True)
    subprocess.run(["npm", "run", "build"], cwd=FRONTEND, env=env, check=True)
    if not complete(FRONTEND):
        raise LaunchError("电脑或手机页面构建不完整，请重新构建。")


@contextmanager
def api_server(app, port=0):
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((HOST, port))
        sock.listen(32)
        service = uvicorn.Server(
            uvicorn.Config(
                app,
                proxy_headers=False,
                access_log=False,
                server_header=False,
                log_level="warning",
                timeout_keep_alive=3,
                timeout_graceful_shutdown=5,
                ws="none",
            )
        )
        worker = threading.Thread(
            target=service.run, kwargs={"sockets": [sock]}, daemon=True
        )
        worker.start()
        try:
            stop = time.monotonic() + 12
            while not service.started:
                if not worker.is_alive() or time.monotonic() > stop:
                    raise LaunchError("拾知后端启动失败，请关闭本次窗口并重新打开。")
                time.sleep(0.04)
            yield f"http://{HOST}:{sock.getsockname()[1]}"
        finally:
            service.should_exit = True
            worker.join(timeout=15)


def free_port(port):
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        probe.bind((HOST, port))
        return probe.getsockname()[1]


@contextmanager
def web_server(api, *, demo, port=0):
    with (
        runtime(FRONTEND) as desktop,
        desktop_server(desktop, api, demo=demo, port=port) as instance,
    ):
        yield instance


@contextmanager
def desktop_server(desktop, api, *, demo, port=0):
    target = free_port(port)
    address = f"http://{HOST}:{target}"
    env = {
        key: os.environ[key]
        for key in ("PATH", "HOME", "TMPDIR", "LANG")
        if key in os.environ
    }
    env.update(
        {
            "NEXT_TELEMETRY_DISABLED": "1",
            "NODE_ENV": "production",
            "BACKEND_URL": api,
            "HOSTNAME": HOST,
            "PORT": str(target),
            "SHIZHI_FRONTEND_PORT": str(target),
            "SHIZHI_DEMO": "1" if demo else "0",
        }
    )
    child = subprocess.Popen(
        ["node", "server.js"],
        cwd=desktop,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        stop = time.monotonic() + 15
        with httpx.Client(trust_env=False, timeout=1.5) as client:
            while child.poll() is None and time.monotonic() < stop:
                try:
                    res = client.get(address + "/api/v1/health")
                    if (
                        res.status_code == 200
                        and res.json() == {"status": "ok"}
                        and child.poll() is None
                    ):
                        break
                except (httpx.HTTPError, ValueError):
                    pass
                time.sleep(0.1)
            else:
                raise LaunchError("无法连接拾知页面，请检查端口与构建。")
        yield address, child
    finally:
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=6)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=4)


def notify(event):
    if os.environ.get("SHIZHI_MAC_MENU") == "1":
        print("SHIZHI_" + event, flush=True)


def copy_invitation(config):
    # Only the explicit "copy" command in the native menu or in Terminal uses the clipboard.
    try:
        subprocess.run(
            ["/usr/bin/pbcopy"],
            input=config.read().invite.encode(),
            check=True,
            timeout=4,
        )
        notify("COPIED")
        print("备用邀请码已复制。仅在需要验证的本机拾知登录框中粘贴。", flush=True)
    except (subprocess.SubprocessError, OSError):
        notify("COPY_FAILED")
        print("复制失败。可以回到运行中的终端按回车进入。", flush=True)


def open_desktop(entry, config):
    from mac_desktop import show_page

    if entry.opening():
        return True
    try:
        if show_page(entry.prepare(config.read().invite)):
            notify("OPENED")
            return True
    except OSError:
        pass
    entry.cancel()
    notify("NO_BROWSER")
    print(
        "无法自动打开默认浏览器。请检查系统浏览器设置后再打开，或使用备用登录。",
        flush=True,
    )
    return False


def run(config, app, *, demo=False, reopen=None, auto_port=False, open_browser=True):
    from app.services.desktop_entry import DesktopEntry
    from app.services.skill_receiver_host import receiver_host

    def stop(*_):
        raise KeyboardInterrupt

    for sig in (signal.SIGINT, signal.SIGHUP, signal.SIGTERM):
        signal.signal(sig, stop)
    try:
        ensure_build()
        with (
            api_server(app, 0 if demo or auto_port else 8421) as api,
            web_server(api, demo=demo, port=0 if demo or auto_port else PORT) as (
                address,
                child,
            ),
            ExitStack() as optional,
        ):
            entry = DesktopEntry(api, address, demo=demo)
            app.state.desktop_entry = entry
            managed = os.environ.get("SHIZHI_MAC_MENU") == "1"
            try:
                if not demo:
                    optional.enter_context(receiver_host(app.state))
                print(
                    "拾知 · " + ("虚构体验" if demo else "本机个人库") + "  " + address,
                    flush=True,
                )
                print(
                    "按回车重新打开。需要在其他浏览器手动登录时输入 C 并回车，按 Control+C 停止。",
                    flush=True,
                )
                if reopen:
                    reopen()  # coalesce double-clicks while the services were starting
                notify("READY")
                if open_browser:
                    open_desktop(entry, config)
                pending = bytearray()
                while child.poll() is None:
                    if entry.expire():
                        notify("NO_BROWSER")
                        print("本次打开已过期，请回到运行中的终端按回车。", flush=True)
                    want_open = reopen is not None and reopen()
                    if sys.stdin.isatty() or managed:
                        if select.select([sys.stdin], [], [], 0.35)[0]:
                            chunk = os.read(sys.stdin.fileno(), 1024)
                            if not chunk:
                                break
                            pending.extend(chunk)
                            lines = pending.split(b"\n")
                            pending = lines.pop()
                            commands = {bytes(line.strip().lower()) for line in lines}
                            if b"quit" in commands:
                                break
                            if b"c" in commands:
                                copy_invitation(config)
                            if b"" in commands or b"open" in commands:
                                want_open = True
                            if len(pending) > 1024:
                                pending.clear()
                    else:
                        time.sleep(0.35)
                    if want_open:
                        open_desktop(entry, config)
                if child.poll() is not None:
                    raise LaunchError("页面服务已退出，请重新打开拾知。")
            finally:
                app.state.desktop_entry = None
                entry.close()
    except KeyboardInterrupt:
        print("已关闭本次拾知。")
    except LaunchError as error:
        print(error)
        return 1
    except subprocess.SubprocessError:
        print("本机依赖或页面构建失败。请核对 Node.js 和 npm 环境后重新打开。")
        return 1
    except (RuntimeError, OSError):
        print(
            "拾知未能启动或已停止。请确认已有窗口已关闭、8421 与 8423 端口可用。未停止其他应用。"
        )
        return 1
    return 0
