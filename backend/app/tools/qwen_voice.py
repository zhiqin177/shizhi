"""One-shot server-side connection to the approved Beijing endpoint."""

import json
import shutil
import subprocess
import time
from pathlib import Path

from app.core.errors import AppError


def unavailable():
    return AppError(
        "qwen_unavailable",
        "千问未返回可核对的语音结果。请核对密钥、网络和本机 Node.js 26，或使用本机语音。",
        503,
    )


def run(kind: str, key: str, value: str, check) -> dict:
    node = shutil.which("node")
    if not node:
        raise unavailable()
    payload = json.dumps({"kind": kind, "key": key, "value": value}).encode()
    check()
    try:
        # Do not inherit account variables, node preload options, proxy or TLS overrides.
        proc = subprocess.Popen(
            [str(Path(node).resolve()), str(Path(__file__).with_suffix(".mjs"))],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env={"LANG": "en_US.UTF-8"},
            cwd="/",
            close_fds=True,
        )
        with proc:
            try:
                deadline = time.monotonic() + 48
                while time.monotonic() < deadline:
                    check()
                    try:
                        out, _ = proc.communicate(payload, timeout=0.25)
                        if proc.returncode != 0 or len(out) > 6_410_000:
                            raise unavailable()
                        return json.loads(out)
                    except subprocess.TimeoutExpired:
                        payload = None
                raise unavailable()
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
    except (OSError, ValueError, subprocess.SubprocessError):
        raise unavailable() from None
