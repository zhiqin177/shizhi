"""Validate a bounded, still PNG original without rendering, fetching or rewriting it."""

import base64
import binascii
import struct
import unicodedata
import zlib

from app.core.errors import AppError
from app.tools import documents

MAX_BYTES = 2 * 1024 * 1024
MAX_BASE64 = 4 * ((MAX_BYTES + 2) // 3)
MAX_SIDE = 4096
MAX_PIXELS = 4_000_000
# Every admitted scanline has one filter byte and at most four bytes per pixel.
MAX_DECODED = 4 * MAX_PIXELS + MAX_SIDE
_MAX_IDAT = 4096
_WINDOW = 64 * 1024
_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_CHANNELS = {0: 1, 2: 3, 4: 2, 6: 4}


def _invalid():
    return AppError(
        "invalid_png",
        "请使用无附加信息、无交错的 8 位静态灰度或真彩 PNG 原图，可带透明通道。",
        422,
    )


def _too_large():
    return AppError("image_too_large", "PNG 应在 2 MiB 内，单边不超过 4096，最多 400 万像素。", 413)


def _chunks(data: memoryview):
    offset = len(_SIGNATURE)
    while offset < len(data):
        if len(data) - offset < 12:
            raise _invalid()
        size, kind = struct.unpack_from(">I4s", data, offset)
        end = offset + 8 + size
        if end + 4 > len(data):
            raise _invalid()
        crc = struct.unpack_from(">I", data, end)[0]
        if zlib.crc32(data[offset + 4 : end]) != crc:
            raise _invalid()
        yield kind, data[offset + 8 : end]
        offset = end + 4


def _inspect_rows(chunks, stride, expected):
    # PNG permits one zlib stream over multiple IDAT chunks. Cap each inflate call
    # and probe just one byte beyond the claimed dimensions, even on the last row.
    decoder = zlib.decompressobj()
    count = written = 0
    for kind, payload in chunks:
        if kind == b"IEND":
            if payload or next(chunks, None) is not None:
                raise _invalid()
            if written != expected or not decoder.eof:
                raise _invalid()
            return
        count += 1
        if kind != b"IDAT" or count > _MAX_IDAT:
            raise _invalid()
        for offset in range(0, len(payload), _WINDOW):
            block = payload[offset : offset + _WINDOW]
            while True:
                limit = min(_WINDOW, expected - written + 1)
                out = decoder.decompress(block, limit)
                if decoder.unused_data or written + len(out) > expected:
                    raise _invalid()
                if any(code > 4 for code in out[(-written) % stride :: stride]):
                    raise _invalid()
                written += len(out)
                block = decoder.unconsumed_tail
                if not block and len(out) < limit:
                    break
    raise _invalid()


def inspect_png(raw: bytes) -> tuple[int, int]:
    """Check the complete image/png stream on upload and before returning stored bytes."""
    if type(raw) is not bytes:
        raise _invalid()
    if len(raw) > MAX_BYTES:
        raise _too_large()
    if not raw.startswith(_SIGNATURE):
        raise _invalid()
    chunks = _chunks(memoryview(raw))
    kind, header = next(chunks, (None, None))
    if kind != b"IHDR" or len(header) != 13:
        raise _invalid()
    width, height, depth, color, compression, filters, interlace = struct.unpack(">IIBBBBB", header)
    channels = _CHANNELS.get(color)
    if not width or not height or not channels or depth != 8 or compression or filters or interlace:
        raise _invalid()
    stride = 1 + channels * width
    total = stride * height
    if max(width, height) > MAX_SIDE or width * height > MAX_PIXELS or total > MAX_DECODED:
        raise _too_large()
    try:
        _inspect_rows(chunks, stride, total)
    except zlib.error:
        raise _invalid() from None
    return width, height


def decode_png(filename: str, content: str) -> tuple[bytes, int, int]:
    """Require a safe basename and canonical base64. Preserve the original bytes exactly."""
    try:
        if type(filename) is not str or len(filename) > 240 or not filename.isprintable():
            raise documents.ReadIssue("unsafe_file")
        for name in (filename, unicodedata.normalize("NFKC", filename)):
            cleaned = documents.safe_filename(name, {".png"})
            documents.require_export_name(cleaned)
    except (documents.ReadIssue, UnicodeError):
        raise AppError("unsafe_filename", "请用安全的 .png 文件名，不含路径或敏感信息。", 422) from None
    if type(content) is not str or not content:
        raise _invalid()
    if len(content) > MAX_BASE64:
        raise _too_large()
    if not content.isascii() or len(content) % 4:
        raise _invalid()
    try:
        raw = base64.b64decode(content, validate=True)
    except (ValueError, binascii.Error):
        raise _invalid() from None
    if len(raw) > MAX_BYTES:
        raise _too_large()
    if base64.b64encode(raw).decode("ascii") != content:
        raise _invalid()
    return raw, *inspect_png(raw)
