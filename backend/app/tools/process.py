"""Bounded, no-shell, private subprocess transport for installed official clients."""

import json
import os
import selectors
import shutil
import signal
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

DSH = "/Applications/DeepSeek Harness.app/Contents/Resources/runtime/cli/bin/dsh"
CODEX = "/Applications/ChatGPT.app/Contents/Resources/codex-cli"


def executable(name: str) -> str | None:
    bundled = DSH if name == "dsh" else CODEX
    options = (bundled, shutil.which(name)) if name == "dsh" else (shutil.which(name), bundled)
    options += (
        str(Path.home() / ".local/bin" / name),
        "/opt/homebrew/bin/" + name,
        "/usr/local/bin/" + name,
    )
    for candidate in options:
        if not candidate or not os.path.isabs(candidate):
            continue
        path = Path(candidate)
        if path.is_file() and os.access(path, os.X_OK):
            return candidate
    return None


def environment() -> dict[str, str]:
    # Do not forward API, endpoint, billing, plugin or shell initialization overrides.
    env = {
        k: os.environ[k]
        for k in ("HOME", "USER", "PATH", "TMPDIR", "LANG", "CODEX_HOME", "DSH_HOME")
        if k in os.environ
    }
    env.update(DSH_TELEMETRY_MODE="DISABLED", NO_COLOR="1")
    return env


class Pipe:
    def __init__(self, process: subprocess.Popen, timeout: float):
        self.process = process
        self.deadline = time.monotonic() + timeout
        self.buffer = bytearray()
        self.size = 0

    def send(self, payload: dict | str):
        line = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
        self.process.stdin.write((line + "\n").encode())
        self.process.stdin.flush()

    def line(self) -> bytes | None:
        with selectors.DefaultSelector() as selector:
            selector.register(self.process.stdout, selectors.EVENT_READ)
            while b"\n" not in self.buffer:
                remaining = self.deadline - time.monotonic()
                if remaining <= 0 or not selector.select(remaining):
                    raise TimeoutError
                chunk = os.read(self.process.stdout.fileno(), 65536)
                if not chunk:
                    if self.buffer:
                        raise ValueError("truncated response")
                    return None
                self.size += len(chunk)
                if self.size > 2_000_000:
                    raise ValueError("client response too large")
                self.buffer.extend(chunk)
            first, _, rest = self.buffer.partition(b"\n")
            self.buffer = rest
            return bytes(first)

    def rpc(self, number: int, method: str, params: dict) -> dict:
        self.send({"method": method, "id": number, "params": params})
        while (line := self.line()) is not None:
            obj = json.loads(line)
            if obj.get("id") == number and not obj.get("method"):
                if not isinstance(obj.get("result"), dict):
                    raise ValueError("account query failed")
                return obj["result"]
        raise ValueError("unexpected client exit")


@contextmanager
def client(args: list[str], timeout: float, extra_env: dict | None = None, cwd: str | None = None):
    with tempfile.TemporaryDirectory(prefix="shizhi-") as temporary:
        process = subprocess.Popen(
            args,
            cwd=cwd or temporary,
            env={**environment(), **(extra_env or {})},
            start_new_session=True,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        try:
            yield Pipe(process, timeout)
        except BaseException:
            if process.poll() is None:
                try:
                    os.killpg(process.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
            raise
        finally:
            try:
                process.stdin.close()
            except BrokenPipeError:
                pass
            try:
                process.wait(timeout=1.5)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(process.pid, signal.SIGTERM)
                    process.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
                except ProcessLookupError:
                    process.wait()
            process.stdout.close()


def version(binary: str) -> str | None:
    import re

    with client([binary, "--version"], 4) as pipe:
        line = pipe.line() or b""
    match = re.fullmatch(rb"(?:codex-cli )?(\d+\.\d+\.\d+(?:-[a-zA-Z0-9.]+)?)\s*", line)
    return match[1].decode() if match else None
