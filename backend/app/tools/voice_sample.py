"""Local, fixed Chinese phrase for an explicitly requested capability check."""

import base64
import io
import subprocess
import tempfile
import wave
from pathlib import Path

from app.core.errors import AppError

PHRASE = "春天到了，小船停在蓝色的桥边。"
WORDS = ("春天", "小船", "蓝色", "桥边")


def sample() -> str:
    """No microphone, downloads, application files or user-provided text."""
    try:
        with tempfile.TemporaryDirectory(prefix="speech-test-") as work:
            source = Path(work) / "test.aiff"
            audio = Path(work) / "sample.wav"
            for command in (
                ["/usr/bin/say", "-v", "Tingting", "-o", str(source), PHRASE],
                [
                    "/usr/bin/afconvert",
                    "-f",
                    "WAVE",
                    "-d",
                    "LEI16@16000",
                    "-c",
                    "1",
                    str(source),
                    str(audio),
                ],
            ):
                subprocess.run(
                    command,
                    cwd=work,
                    env={"PATH": "/usr/bin:/bin", "LANG": "en_US.UTF-8"},
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=True,
                    timeout=8,
                )
            with wave.open(str(audio), "rb") as src:
                if src.getparams()[:3] != (1, 2, 16000) or not 1600 <= src.getnframes() <= 160000:
                    raise ValueError
                raw = src.readframes(src.getnframes())
            buf = io.BytesIO()
            with wave.open(buf, "wb") as dest:
                dest.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
                dest.writeframes(raw)
            return base64.b64encode(buf.getvalue()).decode("ascii")
    except (OSError, subprocess.SubprocessError, wave.Error, ValueError, EOFError):
        raise AppError(
            "voice_sample_unavailable", "本机暂时无法合成验证短句，请检查中文系统语音。", 503
        ) from None
