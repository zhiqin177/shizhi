"""Owner-local opt-in, separate from provider settings and document storage."""

import base64
import os
import re
import secrets
import stat
import struct
import tempfile
from pathlib import Path

from app.core.config import OWNER, Config
from app.core.errors import AppError, conflict
from app.schemas.voice import SaveVoice, VoiceSetting
from app.tools.documents import private_text

_FILENAME = "voice-consent.v1.json"


def _owner(config: Config, owner: str) -> Path:
    if owner != OWNER:
        raise AppError("permission_denied", "请在本机账号中操作。", 403)
    path = config.paths.data
    if path.is_symlink() or path.resolve() != path.absolute():
        raise AppError("unsafe_config", "请核对本机授权位置。", 503)
    return path / _FILENAME


def read(config: Config, owner: str) -> VoiceSetting:
    return read_private(config, owner, _FILENAME, VoiceSetting) or VoiceSetting(
        revision="0" * 32, enabled=False
    )


def read_private(config, owner, filename, schema):
    with config.lock:
        path = _owner(config, owner).with_name(filename)
        try:
            flags = os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW_ANY", os.O_NOFOLLOW)
            with os.fdopen(os.open(path, flags), "rb") as stream:
                meta = os.fstat(stream.fileno())
                if (
                    not stat.S_ISREG(meta.st_mode)
                    or meta.st_mode & 0o077
                    or meta.st_nlink != 1
                    or meta.st_uid != os.getuid()
                    or not 0 < meta.st_size <= 512
                ):
                    raise ValueError
                payload = stream.read(513)
            value = schema.model_validate_json(payload)
            # Only accept this application's exact, versioned representation.
            if payload != value.model_dump_json().encode():
                raise ValueError
            return value
        except FileNotFoundError:
            return None
        except (OSError, ValueError):
            raise AppError("voice_invalid", "无法核对本机语音设置，已停用语音。", 503) from None


def allowed(config: Config, owner: str) -> bool:
    try:
        return read(config, owner).enabled
    except (AppError, OSError):
        return False


def change(config: Config, owner: str, data: SaveVoice) -> VoiceSetting:
    with config.lock:
        current = read(config, owner)
        if current.revision != data.revision:
            raise conflict()
        if data.enabled == current.enabled:
            return current
        updated = VoiceSetting(revision=secrets.token_hex(16), enabled=data.enabled)
        return save_private(config, owner, _FILENAME, updated)


def save_private(config, owner, filename, updated):
    with config.lock:
        path = _owner(config, owner).with_name(filename)
        try:
            fd, name = tempfile.mkstemp(prefix=".voice-", dir=path.parent)
            try:
                with os.fdopen(fd, "wb") as stream:
                    stream.write(updated.model_dump_json().encode())
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(name, path)
            finally:
                Path(name).unlink(missing_ok=True)
        except OSError:
            raise AppError("voice_invalid", "语音设置未能保存，请重新核对。", 503) from None
        return updated


def require(config: Config, owner: str, revision: str) -> None:
    current = read(config, owner)
    if not current.enabled:
        raise AppError("voice_off", "语音输入已关闭，请重新确认权限。", 403)
    if current.revision != revision:
        raise conflict()


def checked_pcm(encoded: str) -> bytes:
    # Accept only the canonical frames created by the browser recorder. No
    # arbitrary container parser, secondary channels, filenames or metadata.
    try:
        raw = base64.b64decode(encoded, validate=True)
        n = len(raw) - 44
        if not (0 < n <= 640000 and n % 2 == 0):
            raise ValueError
        header = struct.pack(
            "<4sI8sIHHIIHH4sI", b"RIFF", n + 36, b"WAVEfmt ", 16, 1, 1, 16000, 32000, 2, 16, b"data", n
        )
        if raw[:44] != header or base64.b64encode(raw).decode("ascii") != encoded:
            raise ValueError
    except (ValueError, TypeError):
        raise AppError("voice_format", "这段语音无效或超过 20 秒，请重新录制。", 422) from None
    if not any(raw[44:]):
        raise AppError("voice_empty", "没有听清，请重说或改用文字。", 422)
    return raw[44:]


def checked_text(raw: str) -> str:
    if not isinstance(raw, str):
        raise AppError("voice_unavailable", "转写结果无法核对。", 503)
    # Do not silently shorten a question. Let its owner edit it to the input limit.
    if (
        len(raw) > 1024
        or private_text(raw)
        or re.search(
            r"(?i)\b(?:secret|token|key|auth|credentials?|private[_ -]?key)\s*[:=：]\s*\S+", raw
        )
        or any(0xD800 <= ord(ch) <= 0xDFFF for ch in raw)
    ):
        raise AppError("voice_format", "转写内容无法安全显示，请重新说一段简短的问题。", 422)
    text = " ".join(raw.split())
    if not text:
        raise AppError("voice_empty", "没有听清，请重说或改用文字。", 422)
    return text
