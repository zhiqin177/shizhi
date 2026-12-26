"""Absolute DOM coordinates must never relocate a quote to an identical passage."""

from itertools import combinations

import pytest

from app.core.errors import AppError
from app.services.reading_spans import select_span


def units(body, stop):
    # Independent of the service's UTF-16 codec.
    return stop + sum(ord(char) > 0xFFFF for char in body[:stop])


def rejected(*args, **kwargs):
    with pytest.raises(AppError) as problem:
        select_span(*args, **kwargs)
    assert problem.value.code == "invalid_selection" and problem.value.status == 422
    assert "敏感测试" not in problem.value.message


def test_dom_selection_uses_the_second_occurrence_and_preserves_spaces():
    body = "序🍊\r\n  请查📘续读。  \r\n  请查📘续读。  \n完"
    # Absolute DOM Range offsets measured with a single original-text node.
    reading = select_span(body, 14, len(body), (18, 29), context=3)
    assert reading == {
        "start": 16,
        "end": 26,
        "utf16_start": 18,
        "utf16_end": 29,
        "quote": "  请查📘续读。  ",
        "before": " \r\n",
        "after": "\n完",
    }
    assert body.find(reading["quote"]) == 4
    rejected(body, 14, len(body), (5, 16))  # same quote at a different position
    rejected(body, 14, len(body), (23, 29))  # inside the second book emoji
    rejected(body, 14, len(body), (18, 23))


def test_every_boundary_in_mixed_text_and_all_half_surrogates():
    # Code points, not grapheme clusters. Never normalize accents, newlines or ZWJ.
    body = "🍋左" + "甲𝄞\t西e\u0301✈️👩🏽‍🔬\r\n乙𠀀" + "右🍎"
    start, end = 2, len(body) - 2
    offsets = {units(body, pos): pos for pos in range(start, end + 1)}
    for left, right in combinations(range(min(offsets), max(offsets) + 1), 2):
        if left not in offsets or right not in offsets:
            rejected(body, start, end, (left, right))
            continue
        lo, hi = offsets[left], offsets[right]
        if not body[lo:hi].strip():
            rejected(body, start, end, (left, right))
            continue
        fragment = select_span(body, start, end, (left, right))
        assert fragment == select_span(body, lo, hi)
        assert fragment["quote"] == body[lo:hi]
        assert (fragment["utf16_start"], fragment["utf16_end"]) == (left, right)
        assert fragment["before"] == fragment["after"] == ""


@pytest.mark.parametrize("length", [0, 4095, 4096, 4097, 119680])
def test_max_selection_and_context_are_measured_in_code_points(length):
    prefix = "🍎" * length
    body = prefix + "𠀀" * 320 + "🍋" * 100
    reading = select_span(body, length, length + 320, context=96)
    assert reading["quote"] == "𠀀" * 320
    assert reading["utf16_start"] == 2 * length and reading["utf16_end"] == 2 * (length + 320)
    assert reading["before"] == prefix[-96:] and reading["after"] == "🍋" * 96
    rejected(body, length, length + 321, (length * 2, length * 2 + 2))


def test_ascii_boundaries_and_surrounding_context_use_actual_selection():
    assert select_span("0123456789", 2, 8, (4, 6), context=2) == {
        "start": 4,
        "end": 6,
        "utf16_start": 4,
        "utf16_end": 6,
        "quote": "45",
        "before": "23",
        "after": "67",
    }
    assert select_span(" X\r\nY\t ", 0, 7)["quote"] == " X\r\nY\t "
    rejected(" \t\r\n", 0, 4)
    rejected(" A\t\nB ", 0, 6, (2, 4))


@pytest.mark.parametrize(
    "start,end",
    [(-1, 2), (2, 2), (3, 1), (1, 4), (False, 1), (0, True), (0.0, 2), (0, "1"), (None, 1)],
)
def test_invalid_passage(start, end):
    rejected("原文一", start, end)


@pytest.mark.parametrize("value", [False, True, -1, 97, 2.0, "2", None])
def test_context_is_optional_but_bounded(value):
    rejected("甲乙", 0, 2, context=value)


@pytest.mark.parametrize(
    "selection",
    [
        (0, 1),
        (1, 4),
        (1, 1),
        (2, 1),
        (-1, 1),
        (1, 10**70),
        (),
        (2,),
        (1, 2, 3),
        (True, 2),
        (1, 2.0),
        (1, "3"),
        [1, 2],
        "12",
        {"a": 1, "b": 2},
        2,
    ],
)
def test_invalid_absolute_selection(selection):
    rejected("前文后文", 1, 3, selection)


@pytest.mark.parametrize(
    "invalid", ["\x00", "\x0b", "\x7f", "\x80", "\u202e", "\u2067", "\ud800", "\udfff"]
)
def test_invalid_characters_never_escape_or_shift_coordinates(invalid):
    for left, right in [("", invalid), (invalid, "")]:
        rejected(left + "敏感测试" + right, len(left), len(left) + 4)
    rejected("敏感测试" + invalid, 0, 5)


@pytest.mark.parametrize("body", [None, 1, True, b"test", ["x"], ""])
def test_reject_missing_or_invalid_body(body):
    rejected(body, 0, 1)
