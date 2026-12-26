"""Private subprocess, allow-listed environment, one local request, no writable cache."""

import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from threading import Lock


def _run(command, directory, timeout, payload=b""):
    with subprocess.Popen(
        command,
        env={"PATH": "/usr/bin:/bin", "TMPDIR": directory, "HOME": directory},
        cwd=directory,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    ) as child:
        try:
            output, _ = child.communicate(payload, timeout=timeout)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            raise
        if child.returncode or len(output) > 262144:
            raise ValueError("local OCR unavailable")
        return output


def _vision(raw: bytes | None) -> bytes:
    if sys.platform != "darwin" or (raw is not None and len(raw) > 2097152):
        raise ValueError("unsupported")
    source = Path(__file__).resolve().with_suffix(".m")
    with tempfile.TemporaryDirectory(prefix="shizhi-ocr-") as directory:
        binary = os.path.join(directory, "reader")
        _run(
            [
                "/usr/bin/clang",
                "-fobjc-arc",
                "-framework",
                "Foundation",
                "-framework",
                "CoreGraphics",
                "-framework",
                "Vision",
                "-framework",
                "ImageIO",
                str(source),
                "-o",
                binary,
            ],
            directory,
            10,
        )
        if raw is None:
            return _run([binary, "--available"], directory, 3)
        return _run([binary], directory, 12, raw)


def recognize(raw: bytes) -> bytes:
    return _vision(raw)


_probe_lock = Lock()
_probe: tuple[float, bool] = (0.0, False)


def available() -> bool:
    """Check runtime language support without using an image. Cache for one minute."""
    global _probe
    with _probe_lock:
        if _probe[0] <= time.monotonic():
            try:
                _vision(None)
                ok = True
            except (OSError, ValueError, subprocess.SubprocessError):
                ok = False
            _probe = (time.monotonic() + 60, ok)
        return _probe[1]
