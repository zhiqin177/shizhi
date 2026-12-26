from dataclasses import FrozenInstanceError
from hashlib import sha256

import pytest

from app.core.errors import AppError
from app.services import companion_routing as routing


def sample():
    return {
        "question": "什么时候？",
        "selection": 2,
        "sentences": ["甲在周二。", "乙在周三。", "仅本月。", "花开了。"],
    }


def first(mode, *refs):
    return routing.dump({"mode": mode, "refs": refs})


def second(mode, *roles):
    return routing.dump({"mode": mode, "roles": roles})


RELATED = first("related", 2)
CONFLICT = first("conflict", 2, 1)
CLARIFY = first("clarify", 1, 2)
DIRECT = first("direct", 2)
ONE = second("direct", "other", "fact", "intro", "other")
TWO = second("related", "fact", "other", "condition", "intro")
THREE = second("conflict", "fact", "fact", "condition", "other")
EMPTY = second("none", "other", "other", "other", "other")


def run(f, g=None):
    calls = []
    x = sample()

    def invoke(arm, system, user):
        calls.append((arm, system, user))
        value = f if arm == "F" else g
        if isinstance(value, BaseException):
            raise value
        return value

    result = routing.select(x, invoke)
    expected = ["F", "G"] if result.used_g else ["F"]
    assert calls == [(arm, routing.SYSTEM[arm], routing.dump(routing.envelope(x))) for arm in expected]
    return result


def test_body_contains_only_original_inputs_and_digest_covers_all_three():
    x = sample()
    x["private"] = "excluded"
    body = '{"问题":"什么时候？","选中位置":2,"原文":["甲在周二。","乙在周三。","仅本月。","花开了。"]}'
    assert routing.dump(routing.envelope(x)) == body
    assert routing.binding(x) == sha256(body.encode()).hexdigest()
    assert routing.binding(x) == routing.binding(sample())
    for field, value in (("selection", 1), ("question", "哪一天？"), ("sentences", ["不同。"])):
        assert routing.binding(x) != routing.binding(x | {field: value})


def test_instruction_bytes():
    assert {k: sha256(v.encode()).hexdigest() for k, v in routing.SYSTEM.items()} == {
        "F": "a7c8d86c53ce42c2d309191b073840b1938f5d27cb044bc9cac2dd181ba085a2",
        "G": "95cfabbda3d7d9cb4d5d37934280ef784db4e758f533363ab3c9a1c0a9c8a165",
    }


@pytest.mark.parametrize(
    ("f", "g", "mode", "refs", "path"),
    [
        (DIRECT, None, "direct", (2,), "first"),
        (first("none"), None, "none", (), "first"),
        (RELATED, ONE, "related", (2,), "restrain"),
        (RELATED, TWO, "related", (1, 3), "second"),
        (RELATED, THREE, "conflict", (1, 2, 3), "second"),
        (RELATED, EMPTY, "none", (), "second"),
        (CONFLICT, THREE, "conflict", (1, 2, 3), "second"),
        (CONFLICT, ONE, "conflict", (1, 2), "preserve"),
        (CONFLICT, TWO, "conflict", (1, 2), "preserve"),
        (CLARIFY, THREE, "clarify", (1, 2), "preserve"),
        (CLARIFY, EMPTY, "clarify", (1, 2), "preserve"),
        (
            CLARIFY,
            second("clarify", "fact", "fact", "condition", "intro"),
            "clarify",
            (1, 2, 3),
            "second",
        ),
    ],
)
def test_paths(f, g, mode, refs, path):
    actual = run(f, g)
    assert actual == routing.Selection(mode, refs, path, path != "first")
    with pytest.raises(FrozenInstanceError):
        actual.mode = "none"


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "not json",
        "[]",
        True,
        None,
        b"{}",
        DIRECT.ljust(257),
        '{"mode":"direct","refs":[2],"refs":[2]}',
        '{"mode":"direct","refs":[2],"answer":"猜测"}',
        '{"mode":"related","refs":"2"}',
        first("direct", 1, 2),
        first("direct"),
        first("none", 1),
        first("unavailable"),
        first("related", 1, 1),
        first("related", 0),
        first("related", 5),
        first("related", True),
        first("related", 2.0),
        first("related", None),
        first("related", []),
        first("conflict", 1),
        first("clarify", 1),
        first("other", 1),
        first("related", 1, 2, 3, 4),
        THREE,
        TimeoutError("timeout"),
        RuntimeError("sensitive"),
        ValueError("sensitive"),
    ],
)
def test_bad_first_stops_without_further_call(bad):
    assert run(bad) == routing.Selection("unavailable", (), "first", False)


@pytest.mark.parametrize(
    "bad",
    [
        "",
        None,
        b"{}",
        DIRECT,
        THREE.ljust(257),
        TimeoutError(),
        RuntimeError(),
        '{"mode":"direct","roles":[],"roles":["fact","intro","intro","intro"]}',
        '{"mode":"direct","roles":["fact","intro","intro","intro"],"extra":1}',
        second("direct", "fact", "fact", "intro", "other"),
        second("related", "fact", "intro", "other"),
        second("related", "fact", "intro", "other", "other", "other"),
        second("related", "fact", "intro", "other", "unsupported"),
        second("related", "fact", "intro", "other", True),
        second("conflict", "fact", "intro", "other", "other"),
        second("related", "fact", "fact", "fact", "condition"),
        second("unavailable", "intro", "intro", "intro", "intro"),
    ],
)
def test_bad_second_never_falls_back_to_first(bad):
    assert run(CONFLICT, bad) == routing.Selection("unavailable", (), "stop", True)


@pytest.mark.parametrize("arm", ["F", "G"])
def test_policy_error_escapes_unchanged(arm):
    error = AppError("stale_preview", "内容已变化", 409)
    with pytest.raises(AppError) as exc:
        run(error if arm == "F" else RELATED, error)
    assert exc.value is error


@pytest.mark.parametrize("arm", ["F", "G"])
def test_changed_input_cannot_be_used(arm):
    x = sample()
    calls = []

    def invoke(stage, *_):
        calls.append(stage)
        if arm == stage:
            x["sentences"][0] = "替换。"
        return RELATED if stage == "F" else TWO

    result = routing.select(x, invoke)
    assert result.mode == "unavailable" and not result.refs
    assert calls == (["F", "G"] if arm == "G" else ["F"])


@pytest.mark.parametrize(
    "bad", [{}, {"selection": True}, {"selection": 5}, {"question": " "}, {"sentences": ["", 1]}]
)
def test_invalid_source_never_sent(bad):
    x = {} if not bad else sample() | bad
    calls = []
    assert routing.select(x, lambda *args: calls.append(args)).mode == "unavailable"
    assert calls == []


@pytest.mark.parametrize(
    ("mode", "refs", "n"),
    [
        ("direct", [1], 1),
        ("direct", (True,), 1),
        ("direct", (1,), False),
        ("related", (2, 1), 2),
        ("none", (), -1),
        ("unavailable", (1,), 1),
        ("unknown", (), 1),
        ("conflict", (1, 1), 1),
        ("related", (1, 2, 3, 4), 4),
        ("clarify", (1,), 3),
    ],
)
def test_reject_invalid_stored_reference(mode, refs, n):
    with pytest.raises(ValueError):
        routing.validate(mode, refs, n)


def test_limits_and_empty_unavailable():
    assert run(DIRECT.ljust(256)).mode == "direct"
    assert run(CONFLICT, THREE.ljust(256)).refs == (1, 2, 3)
    assert routing.validate("unavailable", (), 0) is None
    assert routing.validate("related", (1, 2, 3), 3) is None
