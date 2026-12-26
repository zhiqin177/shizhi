"""Build every image in memory. No shell commands, system image codecs or external files."""

import base64
import struct
import zlib

import pytest

from app.core.errors import AppError
from app.tools import reading_png as png

SIG = b"\x89PNG\r\n\x1a\n"


def chunk(tag, content=b""):
    return (
        struct.pack(">I", len(content)) + tag + content + struct.pack(">I", zlib.crc32(tag + content))
    )


def header(w=1, h=1, depth=8, color=2, method=0, filters=0, interlace=0):
    return chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, depth, color, method, filters, interlace))


IHDR = header()
IEND = chunk(b"IEND")
PIXEL = b"\x00\x0c\x65\x06"
STREAM = zlib.compress(PIXEL)
IDAT = chunk(b"IDAT", STREAM)
GOOD = SIG + IHDR + IDAT + IEND


def encode(data):
    return base64.b64encode(data).decode("ascii")


def error(call, *args, code="invalid_png", status=422):
    with pytest.raises(AppError) as caught:
        call(*args)
    assert (caught.value.code, caught.value.status) == (code, status)
    assert "栖屿" not in caught.value.message


@pytest.mark.parametrize("color,channels", [(0, 1), (2, 3), (4, 2), (6, 4)])
def test_supported_modes_filters_and_arbitrary_chunk_boundaries(color, channels):
    rows = b"".join(bytes((i,)) + bytes(range(4 * channels)) for i in range(5))
    compressed = zlib.compress(rows)
    parts = b"".join(chunk(b"IDAT", bytes((x,))) for x in compressed)
    original = SIG + header(4, 5, color=color) + parts + IEND
    assert png.decode_png("栖屿·图 4.PNG", encode(original)) == (original, 4, 5)
    assert png.inspect_png(original) == (4, 5)


@pytest.mark.parametrize(
    "name",
    [
        None,
        0,
        b"name.png",
        "",
        "foo",
        "栖屿.svg",
        "栖屿.png ",
        " 栖屿.png",
        ".png",
        "栖屿.png\x00",
        "..\\a.png",
        "a/b.png",
        "a..b.png",
        "a／b.png",
        "a%2Fb.png",
        "a\u202eb.png",
        "a\u200bb.png",
        "a\x85b.png",
        "a\tb.png",
        "a\nb.png",
        "栖屿.exe.png",
        "栖屿.ＳＨ.png",
        "栖屿.command.png",
        "私钥.png",
        "token.png",
        "a" + "图" * 79 + ".png",
        "example://a.png",
        "\udfff.png",
    ],
)
def test_safe_filename(name):
    error(png.decode_png, name, encode(GOOD), code="unsafe_filename")


@pytest.mark.parametrize(
    "content",
    [
        None,
        b"abc",
        123,
        "",
        "\udfff",
        "非编码",
        " " + encode(GOOD),
        "\n" + encode(GOOD) + "\n",
        "data:image/png;base64," + encode(GOOD),
        encode(GOOD).rstrip("=")[:-1],
        encode(GOOD) + "====",
        "####",
        "A A=",
    ],
)
def test_canonical_base64(content):
    error(png.decode_png, "栖屿.png", content)


def test_noncanonical_low_bits_rejected_even_when_original_file_valid():
    raw = next(
        x
        for x in (GOOD, SIG + header(color=0) + chunk(b"IDAT", zlib.compress(b"\x00\x01")) + IEND)
        if len(x) % 3
    )
    value = encode(raw)
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
    pos = len(value.rstrip("=")) - 1
    other = value[:pos] + alphabet[alphabet.index(value[pos]) + 1] + value[pos + 1 :]
    assert base64.b64decode(other, validate=True) == raw
    error(png.decode_png, "a.png", other)


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"GIF89a",
        b"\xff\xd8\xff",
        b"<svg/>",
        b"<html/>",
        b"%PDF-1.7",
        b"PK\x03\x04",
        GOOD + IEND,
        GOOD + b"suffix",
        GOOD + GOOD,
        SIG + IDAT + IHDR + IEND,
        SIG + IHDR + IHDR + IDAT + IEND,
        SIG + IHDR + IEND,
        SIG + IHDR + IDAT,
        SIG + IHDR + IDAT + chunk(b"IEND", b"z"),
        SIG + chunk(b"IHDR", b"") + IDAT + IEND,
        SIG + IHDR + struct.pack(">I", 2**32 - 1) + IDAT[4:] + IEND,
        SIG + IHDR + chunk(b"IDAT") * 4096 + IDAT + IEND,
    ],
)
def test_reject_spoofed_incomplete_or_ambiguous_file(data):
    error(png.inspect_png, data)
    error(png.decode_png, "栖屿.png", encode(data))


def test_all_truncations_and_single_byte_corruption():
    assert png.inspect_png(GOOD) == (1, 1)
    for pos, byte in enumerate(GOOD):
        error(png.inspect_png, GOOD[:pos])
        error(png.inspect_png, GOOD[:pos] + bytes((byte ^ 1,)) + GOOD[pos + 1 :])


@pytest.mark.parametrize(
    "kind",
    [
        b"acTL",
        b"fcTL",
        b"fdAT",
        b"eXIf",
        b"iCCP",
        b"tEXt",
        b"zTXt",
        b"iTXt",
        b"PLTE",
        b"tRNS",
        b"pHYs",
        b"ABCD",
    ],
)
def test_no_animation_metadata_or_other_extra_chunks(kind):
    extra = chunk(kind, b"synthetic")
    for pieces in (extra + IDAT, IDAT + extra):
        error(png.inspect_png, SIG + IHDR + pieces + IEND)


@pytest.mark.parametrize(
    "variant",
    [
        header(0),
        header(h=0),
        header(color=3),
        header(color=5),
        header(depth=16),
        header(depth=1),
        header(method=1),
        header(filters=1),
        header(interlace=1),
    ],
)
def test_header_claims(variant):
    error(png.inspect_png, SIG + variant + IDAT + IEND)


@pytest.mark.parametrize(
    "w,h", [(4097, 1), (1, 4097), (2001, 2000), (4096, 4096), (2**32 - 1, 2**32 - 1)]
)
def test_refuse_large_dimensions_before_inflate(monkeypatch, w, h):
    monkeypatch.setattr(zlib, "decompressobj", lambda: pytest.fail("oversize header inflated"))
    error(png.inspect_png, SIG + header(w, h) + IDAT + IEND, code="image_too_large", status=413)


@pytest.mark.parametrize(
    "compressed",
    [
        b"",
        b"broken",
        STREAM[:-1],
        STREAM + b"!",
        STREAM + STREAM,
        zlib.compress(PIXEL[:-1]),
        zlib.compress(PIXEL + b"\0"),
        zlib.compress(b"\x05abc"),
        zlib.compress(bytes(4 * 1024 * 1024)),
    ],
)
def test_check_exactly_one_complete_bounded_zlib_stream(compressed):
    error(png.inspect_png, SIG + IHDR + chunk(b"IDAT", compressed) + IEND)


def test_new_zlib_stream_cannot_hide_in_later_chunk():
    error(png.inspect_png, SIG + IHDR + IDAT + IDAT + IEND)


def test_filter_validation_across_output_windows():
    # 257 bytes per scanline, crossing the 64 KiB validation boundary.
    rows = bytearray(257 * 300)
    rows[65536] = 255

    def read():
        return png.inspect_png(
            SIG + header(256, 300, color=0) + chunk(b"IDAT", zlib.compress(rows)) + IEND
        )

    assert read() == (256, 300)
    rows[257 * 256] = 5
    error(read)


@pytest.mark.parametrize("w,h", [(1, 4096), (4096, 1), (2000, 2000), (255, 256)])
def test_exact_dimensions_and_full_inflate_window(w, h):
    color = 0 if w == 255 else 6
    stride = 1 + w * (1 if color == 0 else 4)
    encoded = zlib.compress(bytes(stride * h))
    assert png.inspect_png(SIG + header(w, h, color=color) + chunk(b"IDAT", encoded) + IEND) == (w, h)


def uncompressed_image(w, h, extra_chunks):
    # Stored DEFLATE blocks have fixed sizes independent of compressor version.
    plain = bytes((w + 1) * h)
    stream = bytearray(b"\x78\x01")
    for pos in range(0, len(plain), 65535):
        block = plain[pos : pos + 65535]
        stream += (
            struct.pack("<BHH", int(pos + len(block) == len(plain)), len(block), 65535 - len(block))
            + block
        )
    stream += struct.pack(">I", zlib.adler32(plain))
    return SIG + header(w, h, color=0) + chunk(b"IDAT") * extra_chunks + chunk(b"IDAT", stream) + IEND


def test_file_limit_even_when_base64_character_count_is_equal():
    exact = uncompressed_image(3750, 559, 10)
    over = uncompressed_image(3465, 605, 0)
    assert len(exact) == png.MAX_BYTES == 2 * 1024 * 1024 and len(over) == len(exact) + 1
    assert len(encode(exact)) == len(encode(over)) == png.MAX_BASE64
    assert png.decode_png("a.png", encode(exact)) == (exact, 3750, 559)
    for larger in (over, over + b"\0"):
        error(png.decode_png, "a.png", encode(larger), code="image_too_large", status=413)
        error(png.inspect_png, larger, code="image_too_large", status=413)


def test_raw_requires_immutable_bytes():
    for data in [None, 12, bytearray(GOOD), memoryview(GOOD), encode(GOOD)]:
        error(png.inspect_png, data)


def test_small_header_limits_the_first_inflate_request(monkeypatch):
    stream = zlib.compress(bytes(4 * 1024 * 1024))
    decoder = zlib.decompressobj()
    calls = []

    class Guard:
        def decompress(self, data, limit):
            calls.append(limit)
            assert 0 < limit <= 5
            return decoder.decompress(data, limit)

        @property
        def unused_data(self):
            return decoder.unused_data

    monkeypatch.setattr(zlib, "decompressobj", Guard)
    error(png.inspect_png, SIG + IHDR + chunk(b"IDAT", stream) + IEND)
    assert calls == [5]
