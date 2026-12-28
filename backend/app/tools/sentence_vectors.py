"""Read the already installed Apple Chinese sentence model, without downloads."""

import json
import math
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from threading import Lock

from app.core.errors import AppError
from app.tools.local_worker import run

_lock = Lock()


@dataclass(frozen=True)
class Capability:
    revision: int
    dimension: int

    @property
    def label(self):
        return f"Apple 中文句向量 · 版本 {self.revision} · {self.dimension} 维"


def _request(mode: str, payload: bytes = b""):
    if sys.platform != "darwin" or "SHIZHI_INSTANCE_DIR" in os.environ:
        raise ValueError("isolated")
    if not any(
        Path(p).is_file()
        for p in (
            "/Applications/Xcode.app/Contents/Developer/Toolchains/XcodeDefault.xctoolchain/usr/bin/clang",
            "/Library/Developer/CommandLineTools/usr/bin/clang",
        )
    ):
        raise ValueError("unavailable")
    if len(payload) > 131072 or mode not in ("--check", "--distances"):
        raise ValueError("invalid input")
    if not _lock.acquire(blocking=False):
        raise ValueError("busy")
    try:
        with tempfile.TemporaryDirectory(prefix="shizhi-nl-") as folder:
            binary = os.path.join(folder, "distance")
            run(
                [
                    "/usr/bin/clang",
                    "-fobjc-arc",
                    "-framework",
                    "Foundation",
                    "-framework",
                    "NaturalLanguage",
                    "-mmacosx-version-min=13.0",
                    str(Path(__file__).with_suffix(".m").resolve()),
                    "-o",
                    binary,
                ],
                7,
                folder,
            )
            return json.loads(run([binary, mode], 3 if mode == "--check" else 10, folder, payload))
    finally:
        _lock.release()


def _metadata(data):
    if (
        type(data) is not dict
        or set(data) != {"revision", "dimension"}
        or any(type(x) is not int or not 0 < x <= 65536 for x in data.values())
    ):
        raise ValueError("invalid model metadata")
    return Capability(**data)


def available() -> Capability | None:
    # No user inputs, no file enumeration and no automatic asset download.
    try:
        return _metadata(_request("--check"))
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def unavailable():
    return AppError(
        "vectors_unavailable",
        "本机句向量不可用或已变化。请在模型偏好中重新核对，或选择本机全文检索和逐问补查。",
        409,
    )


def distances(capability: Capability, question: str, rows: list[str]) -> list[float]:
    try:
        if (
            not 1 <= len(rows) <= 48
            or not 1 <= len(question) <= 140
            or any(not 1 <= len(row) <= 320 for row in rows)
        ):
            raise ValueError
        packet = json.dumps(
            dict(
                revision=capability.revision, dimension=capability.dimension, query=question, rows=rows
            ),
            ensure_ascii=False,
        ).encode("utf8")
        data = _request("--distances", packet)
        if type(data) is not dict or "distances" not in data:
            raise ValueError
        scores = data.pop("distances")
        if (
            _metadata(data) != capability
            or type(scores) is not list
            or len(scores) != len(rows)
            or any(
                type(x) not in (int, float) or not 0 <= x <= 2 or not math.isfinite(x) for x in scores
            )
        ):
            raise ValueError
        return scores
    except (OSError, ValueError, subprocess.SubprocessError):
        raise unavailable() from None
