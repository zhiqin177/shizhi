"""A local, bounded macOS speech worker. Only PCM goes over stdin. No audio files."""

import json
import os
import platform
import subprocess
import sys
import tempfile
from pathlib import Path
from threading import Lock

from app.core.errors import AppError
from app.tools.local_worker import run as _run


def build_worker(directory: str) -> str:
    if sys.platform != "darwin" or int(platform.mac_ver()[0].split(".")[0]) < 26:
        raise ValueError("requires macOS 26")
    cpu = platform.machine()
    if cpu not in ("x86_64", "arm64"):
        raise ValueError("unsupported platform")
    # Do not run the Apple toolchain stub on a machine without developer tools.
    if not any(
        Path(path).is_file()
        for path in (
            "/Applications/Xcode.app/Contents/Developer/Toolchains/XcodeDefault.xctoolchain/usr/bin/swiftc",
            "/Library/Developer/CommandLineTools/usr/bin/swiftc",
        )
    ):
        raise ValueError("no local compiler")
    source = Path(__file__).resolve().with_suffix(".swift")
    binary = os.path.join(directory, "voice")
    _run(
        [
            "/usr/bin/swiftc",
            "-parse-as-library",
            "-swift-version",
            "6",
            "-target",
            f"{cpu}-apple-macosx26.0",
            "-module-cache-path",
            os.path.join(directory, "modules"),
            str(source),
            "-o",
            binary,
        ],
        40,
        directory,
    )
    return binary


class MacSpeech:
    """One lazily prepared worker per app. No model probe on page load or startup."""

    def __init__(self):
        self._lock = Lock()
        self._runtime = None

    def _start(self):
        if self._runtime is None:
            runtime = tempfile.TemporaryDirectory(prefix="shizhi-speech-")
            try:
                binary = build_worker(runtime.name)
            except Exception:
                runtime.cleanup()
                raise
            self._runtime = runtime, binary
        return self._runtime

    def close(self):
        with self._lock:
            if self._runtime is not None:
                self._runtime[0].cleanup()
                self._runtime = None

    def run(self, pcm: bytes | None) -> str:
        if not self._lock.acquire(blocking=False):
            raise AppError("voice_busy", "正在处理另一段语音，请稍后重试。", 429)
        try:
            if pcm is not None and (not pcm or len(pcm) > 640000 or len(pcm) % 2):
                raise ValueError("invalid size")
            runtime, binary = self._start()
            if pcm is None:
                if _run([binary, "--check"], 8, runtime.name).strip() != b"ready":
                    raise ValueError("no local Chinese speech assets")
                return "ready"
            raw = _run([binary, "--transcribe"], 22, runtime.name, pcm)
            result = json.loads(raw)
            if type(result) is not dict or set(result) != {"text"} or type(result["text"]) is not str:
                raise ValueError("invalid transcript")
            return result["text"]
        except (OSError, ValueError, subprocess.SubprocessError):
            raise AppError(
                "voice_unavailable", "本机中文转写暂不可用。请检查已安装的语言或改用文字。", 503
            ) from None
        finally:
            self._lock.release()
