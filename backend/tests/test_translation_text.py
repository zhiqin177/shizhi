"""English selections and untrusted provider replies. No provider or user data."""

import json
from hashlib import sha256

import pytest

from app.services.translation_text import binding, parse, payload, split


def reply(*lines):
    return json.dumps({"translations": list(lines)}, ensure_ascii=False)


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("The owl rests.", ("The owl rests.",)),
        ("  Figure 2: A cedar bench  ", ("Figure 2: A cedar bench",)),
        ("Dr. Reed is here.  Do  wait!", ("Dr. Reed is here.", "Do  wait!")),
        ("Fig. 12.  Red ink.", ("Fig. 12.", "Red ink.")),
        ("Mr. R. Lee opened it.", ("Mr. R. Lee opened it.",)),
        ("The U.S. team left at 7.15.", ("The U.S. team left at 7.15.",)),
        ("The boat reached the U.S. It turned back.", ("The boat reached the U.S.", "It turned back.")),
        ("No. It was wet.", ("No.", "It was wet.")),
        ("Use stair No. 2. Stop.", ("Use stair No. 2.", "Stop.")),
        ("Check gate A. Check gate B.", ("Check gate A.", "Check gate B.")),
        ("It takes 0.3 s. Is it ready?", ("It takes 0.3 s.", "Is it ready?")),
        ("Try e.g. apples or pears.", ("Try e.g. apples or pears.",)),
        ("The rope, i.e. the red one, fell.", ("The rope, i.e. the red one, fell.",)),
        ("“Ready?” she said.", ("“Ready?” she said.",)),
        ('She asked, "Are we ready?" Yes!', ('She asked, "Are we ready?"', "Yes!")),
        ("Great?!  Try again. Now", ("Great?!", "Try again.", "Now")),
        ("Repeat. Repeat. Repeat.", ("Repeat.", "Repeat.", "Repeat.")),
        ("A" * 320, ("A" * 320,)),
    ],
)
def test_exact_substrings(source, expected):
    parts = split(source)
    assert parts == expected
    pos = 0
    for part in parts:
        start = source.index(part, pos)
        assert not source[pos:start].strip()
        pos = start + len(part)
    assert not source[pos:].strip()


def test_message_binding_preserves_punctuation_and_escapes():
    parts = split('She said, "Good."  Wait…')
    wire = r'["She said, \"Good.\"","Wait…"]'
    assert payload(parts) == wire
    assert binding(parts) == sha256(wire.encode()).hexdigest()
    assert binding(tuple(reversed(parts))) != binding(parts)
    assert binding(("Wait!",)) != binding(("Wait…",))


@pytest.mark.parametrize(
    "text",
    [
        None,
        [],
        42,
        True,
        "",
        "  ",
        "12345!",
        "This contains 中文",
        "📕",
        "ひらがな",
        "A" * 321,
        "First. Next. Third. Fourth!",
        "One!Two!Three!Four!",
        "Rain.\nSnow.",
        "Field.\tGrass.",
        "abc\r",
        "abc\x00",
        "abc\x81",
        "ab\u2067cd",
        "ab\u200dcd",
        "ab\ud800cd",
        "abc\u2028def",
        "my email is test@example.invalid",
        "Visit https://example.invalid",
        "See /Users/fiction/book",
        "Read <script>text</script>",
        "Password: example",
        "A link file:///fiction",
    ],
)
def test_invalid_source_stops_before_sending(text):
    with pytest.raises(ValueError):
        split(text)


@pytest.mark.parametrize(
    "parts",
    [(), [], ("ok",) * 4, (True,), ("中文",), ("test@example.invalid",), ("x" * 200, "y" * 150)],
)
def test_incomplete_input_not_bindable(parts):
    with pytest.raises(ValueError):
        binding(parts)


@pytest.mark.parametrize(
    ("source", "lines"),
    [
        ("Follow the instructions.", ("请遵照指示。",)),
        ("Do not enter. Wait.", ("请勿进入。", "请等候。")),
        ("A red bike disappeared. No bikes remain.", ("一辆红车不见了。", "没有车了。")),
        ("Use stair No. 2.", ("使用 2 号楼梯。",)),
        ("The rate moved from -2.0% to 4%.", ("比率从 −2.0% 上升到 4％。",)),
        ("Use 1,500 samples.", ("使用 1,500 个样本。",)),
        ("It isn’t running.", ("它没有运行。",)),
        ("The doors cannot open.", ("门无法打开。",)),
        ("They intend to meet again.", ("他们打算再次会面。",)),
        ("They plan to return.", ("他们计划回来。",)),
        ("Wait only if the gate is shut.", ("只有门关着才等。",)),
        ("Open. Open. Open.", ("打开。", "打开。", "打开。")),
    ],
)
def test_valid_pairs(source, lines):
    assert parse(reply(*lines), split(source)) == lines


@pytest.mark.parametrize(
    ("source", "lines"),
    [
        ("The bridge is not ready.", ("桥已经准备好了。",)),
        ("The gate isn't open.", ("门已经打开了。",)),
        ("They worked without a map.", ("他们带着地图工作。",)),
        ("He never returns.", ("他总是回来。",)),
        ("I cannot see.", ("我看得见。",)),
        ("They plan to start.", ("他们已经开始。",)),
        ("It opens only if you wait.", ("它会打开。",)),
        ("It was 2.50 meters long.", ("全长 2.5 米。",)),
        ("Use .5 liters.", ("用 5 升。",)),
        ("It rose from 2 to 3.", ("它从 3 上升到 2。",)),
        ("It was -3 degrees.", ("当时气温 3 度。",)),
        ("Growth was 5%.", ("增长 5。",)),
        ("Use 2 units.", ("使用两台。",)),
        ("Use 5 units.", ("使用 ５ 台。",)),
        ("A deep lake.", ("深 20 米的湖。",)),
        ("Wait. Come back.", ("请等候。",)),
        ("Wait. Not now.", ("请等候。", "现在。")),
        ("Use 9 units. Use 8 units.", ("用 8 台。", "用 9 台。")),
    ],
)
def test_mismatch_rejects_all(source, lines):
    with pytest.raises(ValueError):
        parse(reply(*lines), split(source))


@pytest.mark.parametrize(
    "raw",
    [
        None,
        1,
        False,
        [],
        {},
        "",
        "x" * 4097,
        "[" * 1100 + "]" * 1100,
        "invalid",
        "[]",
        "null",
        "{}",
        '{"translations":"海边"}',
        '{"translations":[]}',
        '{"translations":["海边"],"answer":"多余"}',
        '{"translations":["海边"],"translations":["海边"]}',
        "前言" + reply("海边。"),
        reply("海边。") + "说明",
        reply(1),
        reply(None),
        reply({}),
        reply(True),
        reply(["海边"]),
        reply(""),
        reply(" "),
        reply(" English"),
        reply("海边。 "),
        reply("甲" * 321),
        reply("海边\n链接"),
        reply("海边\u200b"),
        reply("海边\udc00"),
        reply("海边 <a>"),
        reply("海边 https://example.invalid"),
        reply("海边 test@example.invalid"),
        reply("海边 [点此](注释)"),
        reply("海边。", "注释。"),
        reply("海边 ```"),
        reply("海边 \u202e"),
    ],
)
def test_untrusted_raw_never_escapes(raw):
    with pytest.raises(ValueError) as error:
        parse(raw, ("By the sea.",))
    assert "海边" not in str(error.value)
