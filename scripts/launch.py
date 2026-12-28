"""Local desktop and an optional separate loopback reader. Never print the invitation or put it in a URL."""

import argparse
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

import httpx
import uvicorn

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "scripts"))
from local_runtime import LaunchError, desktop_root

try:
    override = os.environ.get("SHIZHI_INSTANCE_DIR")
    isolated = (
        bool(override)
        and (Path(override) / "data").resolve() != (PROJECT / "data").resolve()
    )
    EDITION = desktop_root(PROJECT, isolated=__name__ != "__main__" or isolated)
except LaunchError as exc:
    raise SystemExit(str(exc)) from None
if EDITION != PROJECT:
    sys.dont_write_bytecode = True
sys.path[:0] = [str(EDITION / "backend"), str(EDITION / "scripts")]
from app.core.config import Config, Paths

HOST = "127.0.0.1"
PORT = 8421


def show_browser(url, section=""):
    for _ in range(120):
        try:
            response = httpx.get(url + "/api/v1/health", timeout=1, trust_env=False)
            if response.status_code == 200:
                webbrowser.open(url + section)
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.15)


def serve(config, app, port=PORT, *, section=""):
    with socket.socket() as server:
        try:
            server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            server.bind((HOST, port))
            server.listen()
        except OSError:
            print(
                "本机端口 8421 已被占用。若已启动拾知，请回到原窗口。没有停止其他应用。"
            )
            return 1
        url = f"http://{HOST}:{server.getsockname()[1]}"
        if (
            shutil.which("pbcopy")
            and sys.stdin.isatty()
            and input("此为旧版隔离回归。输入 C 并回车可复制邀请码，直接回车跳过。")
            .strip()
            .lower()
            == "c"
        ):
            subprocess.run(
                ["/usr/bin/pbcopy"], input=config.read().invite.encode(), check=True
            )
            print("邀请码已复制。请只在拾知登录框按 ⌘V，登录后复制其他文字即可覆盖。")
        else:
            print("未写入剪贴板。如需使用旧版回归，可重新打开后选择复制。")
        print(f"拾知在 {url} 启动，按 Control+C 停止。")
        threading.Thread(target=show_browser, args=(url, section), daemon=True).start()
        service = uvicorn.Server(
            uvicorn.Config(
                app,
                host=HOST,
                port=server.getsockname()[1],
                proxy_headers=False,
                access_log=False,
                log_level="warning",
            )
        )
        service.run(sockets=[server])
    return 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--reader-origin", help="可选，仅连接本人已配置的独立 HTTPS 阅读端"
    )
    parser.add_argument(
        "--legacy-reader", action="store_true", help="仅供阶段 2 隔离回归"
    )
    parser.add_argument(
        "--auto-port", action="store_true", help="为独立桌面实例分配空闲端口"
    )
    parser.add_argument("--no-open", action="store_true", help="启动后不自动打开浏览器")
    args = parser.parse_args()
    if args.reader_origin and (args.auto_port or args.no_open):
        parser.error("独立阅读端使用固定端口和桌面入口。")
    paths = (
        Paths.local()
        if EDITION == PROJECT
        else Paths(PROJECT / "data", PROJECT / "backend/.env")
    )
    if not args.reader_origin:
        from desk_host import run
        from mac_desktop import instance

        try:
            with instance(paths) as reopen:
                if reopen is None:
                    print("拾知已在运行，正在原个人库打开。", flush=True)
                    return 0
                from app.main import app, create_app

                if EDITION != PROJECT:
                    from app.tools.installed import installed_applications

                    app = create_app(
                        paths, legacy_ui=False, discoverer=installed_applications
                    )

                return run(
                    Config(paths),
                    app,
                    reopen=reopen,
                    auto_port=args.auto_port,
                    open_browser=not args.no_open,
                )
        except (LaunchError, OSError, RuntimeError):
            print("请从自己的拾知文件夹启动，确认该目录能保存本机资料。", flush=True)
            return 1
    if args.legacy_reader and paths.data.resolve() == (PROJECT / "data").resolve():
        print("旧版回归只限隔离库，未启动。")
        return 2
    from app.core.errors import AppError
    from app.main import create_app
    from app.tools.installed import installed_applications
    from reader_host import trusted

    try:
        reader = trusted(args.reader_origin, formal=not args.legacy_reader)
    except (AppError, ValueError):
        print("阅读地址格式无效，未启动。")
        return 2
    print(
        "即将启用独立阅读入口，新设备默认仅读取公开资讯摘录。原文、研究摘要和项目进度需逐条核准，旧配对保留原范围。管理端仍只限本机。"
    )
    print(
        "请仅使用本人信任并控制的 HTTPS 中继。中继能向手机提供网页，不能视为完全不可信。"
    )
    if (
        input("确认只把本人中继转到 127.0.0.1:8422，请输入 开启只读 并回车：").strip()
        != "开启只读"
    ):
        print("未开启。")
        return 1
    config = Config(paths)
    if args.legacy_reader:
        return serve(config, create_app(config.paths, reader=reader))
    from desk_host import run

    return run(
        config,
        create_app(
            config.paths,
            reader=reader,
            legacy_ui=False,
            discoverer=installed_applications,
        ),
    )


if __name__ == "__main__":
    sys.exit(main())
