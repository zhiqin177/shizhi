"""Project a verified passage onto the exact text used to measure a DOM selection."""

import re

from app.core.errors import AppError
from app.tools.documents import CONTROL

# Preserve tabs, LF and CR. Reject malformed Unicode and unsafe direction overrides.
_INVALID = re.compile(CONTROL.pattern + r"|[\x80-\x9f\ud800-\udfff]")
_CHUNK = 4096


def _invalid() -> AppError:
    return AppError("invalid_selection", "选区无效，请在原文范围内重新选择。", 422)


def _prefix_units(body: str, stop: int) -> int:
    """Count UTF-16 units without allocating a second copy of an entire article."""
    if body.isascii():
        return stop
    return sum(
        len(body[i : min(i + _CHUNK, stop)].encode("utf-16-le")) // 2 for i in range(0, stop, _CHUNK)
    )


def select_span(
    body: str,
    start: int,
    end: int,
    selection_utf16: tuple[int, int] | None = None,
    context: int = 0,
) -> dict:
    """Both half-open coordinates refer to the unmodified, whole document.

    The caller verifies access, version and passage identity before requesting context.
    Only a subrange of that exact passage can be selected.
    """
    if (
        type(body) is not str
        or type(start) is not int
        or type(end) is not int
        or type(context) is not int
        or not 0 <= start < end <= len(body)
        or end - start > 320
        or not 0 <= context <= 96
        or _INVALID.search(body)
    ):
        raise _invalid()

    base = _prefix_units(body, start)
    raw = body[start:end].encode("utf-16-le")
    left, right = base, base + len(raw) // 2
    if selection_utf16 is not None:
        if (
            type(selection_utf16) is not tuple
            or len(selection_utf16) != 2
            or any(type(value) is not int for value in selection_utf16)
        ):
            raise _invalid()
        first, last = selection_utf16
        if not left <= first < last <= right:
            raise _invalid()
        # Strict decoding rejects either endpoint landing between two surrogate units.
        a, b = 2 * (first - base), 2 * (last - base)
        try:
            start += len(raw[:a].decode("utf-16-le"))
            end = start + len(raw[a:b].decode("utf-16-le"))
        except UnicodeDecodeError:
            raise _invalid() from None
        left, right = first, last

    quote = body[start:end]
    if not quote.strip():
        raise _invalid()
    return {
        "start": start,
        "end": end,
        "utf16_start": left,
        "utf16_end": right,
        "quote": quote,
        "before": body[max(0, start - context) : start],
        "after": body[end : end + context],
    }
