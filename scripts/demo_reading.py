"""Standalone local 2-5 reading trial. No personal application, relay, OS scan, or general model route."""

import argparse
import os
import sys
import time
import webbrowser
from pathlib import Path

import httpx
from desk_host import api_server

PRODUCT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PRODUCT / "backend"))
from reading_trial.web import application

PORT = 0


def main():
    parser = argparse.ArgumentParser(description="拾知 · 伴读试读")
    parser.add_argument("--no-open", action="store_true")
    parser.add_argument("--port", type=int, default=PORT)
    args = parser.parse_args()
    if "SHIZHI_INSTANCE_DIR" in os.environ:
        raise SystemExit("独立试读不接受个人资料目录。")
    address = f"http://127.0.0.1:{args.port}"
    if args.port:
        try:
            check = httpx.get(address + "/trial/health", timeout=1, trust_env=False)
        except httpx.HTTPError:
            pass
        else:
            if check.status_code != 200 or check.json() != {
                "name": "shizhi-reading-25"
            }:
                raise SystemExit("试读端口被其他应用占用。")
            if not args.no_open:
                webbrowser.open(address + "/phone")
            return
    with api_server(application(live=False), args.port) as address:
        print("拾知 · 仅限本机的虚构试读", address + "/phone", flush=True)
        print("电脑布局", address + "/", flush=True)
        print("按 Control + C 停止试读。", flush=True)
        if not args.no_open:
            webbrowser.open(address + "/phone")
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
