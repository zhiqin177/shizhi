"""No process launch or real account access. All transport boundaries are replaced."""

from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from app.core.errors import AppError
from app.services.companion_routing import SYSTEM, dump
from app.tools import accounts, process
from app.tools.companion_flash import FlashSelector

_BODY = '{"问题":"站台？","选中位置":1,"原文":["小站。"]}'
_TEXT = '{"mode":"direct","refs":[1]}'


@pytest.fixture
def fake(monkeypatch):
    state = SimpleNamespace(
        events=[],
        attempts=[],
        account={
            "status": "verified",
            "bonus": [{"currency": "CNY", "balance": "0.003"}],
            "recharge": [{"currency": "CNY", "balance": "0.020"}],
        },
        release="0.3.0-rc.5",
        ready={"ready": True, "model": "deepseek-flash"},
        reply={
            "id": 1,
            "text": _TEXT,
            "ms": 42,
            "first": 12,
            "status": "stop",
            "input": 10,
            "cached": 20,
            "write": 1,
            "output": 7,
            "error": None,
        },
        send_error=None,
        query_error=None,
        delay=0,
    )

    def query(exe, release, timeout):
        state.events.append("balance")
        assert (exe, release, timeout) == ("fake-client", "0.3.0-rc.5", 20)
        if state.query_error:
            raise state.query_error
        return state.account

    class FakePipe:
        def __init__(self):
            self.lines = iter([b"no output", state.ready, state.reply, None])

        def send(self, packet):
            state.attempts.append(packet)
            state.events.append("send")
            if state.send_error:
                raise state.send_error

        def line(self):
            item = next(self.lines)
            if isinstance(item, Exception):
                raise item
            if item is None or isinstance(item, bytes):
                return item
            return b"SZE:" + dump(item).encode()

    @contextmanager
    def transport(args, timeout):
        assert args[:3] == ["fake-client", "sdk", "--patch"]
        assert args[-1].endswith("/companion_flash.yml") and timeout == 50
        state.events.append("open")
        try:
            yield FakePipe()
        finally:
            state.events.append("close")

    monkeypatch.setattr(process, "executable", lambda name: "fake-client" if name == "dsh" else None)
    monkeypatch.setattr(process, "version", lambda _: state.release)
    monkeypatch.setattr(process, "client", transport)
    monkeypatch.setattr(accounts, "harness_request", query)
    return state


def test_request_has_two_authorization_checks_and_no_body_in_metrics(fake):
    selector = FlashSelector()
    assert selector.records == []
    with accounts.guard_dispatch(lambda: fake.events.append("check")):
        assert selector("F", SYSTEM["F"], _BODY) == _TEXT
    assert fake.events == ["check", "check", "balance", "open", "check", "send", "close"]
    assert fake.attempts == [{"id": 1, "system": SYSTEM["F"], "user": _BODY}]
    assert selector.records == [
        {
            "arm": "F",
            "first": 12,
            "ms": 42,
            "input": 10,
            "cached": 20,
            "write": 1,
            "output": 7,
            "status": "stop",
            "error": None,
        }
    ]
    assert FlashSelector().records == []


def test_each_stage_checks_fresh_balance(fake):
    selector = FlashSelector()
    selector("F", SYSTEM["F"], _BODY)
    fake.account["bonus"] = []
    with pytest.raises(RuntimeError):
        selector("G", SYSTEM["G"], _BODY)
    assert fake.events.count("balance") == 2 and len(selector.records) == len(fake.attempts) == 1


@pytest.mark.parametrize("point", ["balance", "send"])
def test_policy_revocation_stops_dispatch(fake, point):
    selector = FlashSelector()
    error = AppError("no_permission", "内容已变更", 409)
    n = 0

    def guard():
        nonlocal n
        n += 1
        if n == (2 if point == "balance" else 3):
            raise error

    with accounts.guard_dispatch(guard), pytest.raises(AppError) as caught:
        selector("F", SYSTEM["F"], _BODY)
    assert caught.value is error
    assert fake.events == ([] if point == "balance" else ["balance", "open", "close"])
    assert selector.records == fake.attempts == []


@pytest.mark.parametrize(
    "patch",
    [
        {"status": "unknown"},
        {"status": "signed_out"},
        {"status": "verified", "bonus": [], "recharge": []},
        {"bonus": [{"currency": "USD", "balance": "200"}]},
        {"bonus": [{"currency": "CNY", "balance": False}]},
        {"bonus": [{"currency": "CNY", "balance": "NaN"}]},
        {"bonus": [{"currency": "CNY", "balance": "Infinity"}]},
        {"bonus": [{"currency": "CNY", "balance": "0.002999"}]},
        {"recharge": [{"currency": "CNY", "balance": -1}]},
        {"recharge": None},
        {"recharge": [{}]},
    ],
)
def test_unconfirmed_wallet_prevents_start(fake, patch):
    fake.account.update(patch)
    selector = FlashSelector()
    with pytest.raises(RuntimeError):
        selector("G", SYSTEM["G"], _BODY)
    assert fake.events == ["balance"] and selector.records == []


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("release", "0.3.0"),
        ("release", None),
        ("ready", None),
        ("ready", {"ready": True, "model": "other"}),
        ("ready", {"ready": 1, "model": "deepseek-flash"}),
        ("ready", {"error": "secret"}),
        ("ready", TimeoutError("secret")),
        ("query_error", RuntimeError("secret")),
    ],
)
def test_unavailable_client_has_no_attempt(fake, field, value):
    setattr(fake, field, value)
    selector = FlashSelector()
    with pytest.raises(RuntimeError) as caught:
        selector("F", SYSTEM["F"], _BODY)
    assert "secret" not in str(caught.value)
    assert fake.attempts == selector.records == []
    if field == "release":
        assert fake.events == []


@pytest.mark.parametrize(
    ("a", "s", "u"),
    [
        ("H", SYSTEM["F"], _BODY),
        ("F", SYSTEM["G"], _BODY),
        ("F", "custom", _BODY),
        ("G", SYSTEM["G"], ""),
        ("G", SYSTEM["G"], "😀" * 1901),
    ],
)
def test_wrong_or_oversized_frame_denied_before_lookup(fake, a, s, u):
    with pytest.raises(RuntimeError):
        FlashSelector()(a, s, u)
    assert fake.events == []


@pytest.mark.parametrize(
    "patch",
    [
        {"id": 2},
        {"id": True},
        {"first": 43},
        {"ms": -1},
        {"ms": 45001},
        {"ms": True},
        {"input": False},
        {"cached": -1},
        {"output": 20001},
        {"input": None},
        {"write": 0.5},
        {"input": 19999, "output": 799},
        {"status": "max-tokens", "error": "finish"},
        {"status": "secret"},
        {"error": "secret"},
        {"text": None},
        {"text": " "},
        {"text": "A" * 257},
    ],
)
def test_reply_failure_sanitized_not_retried(fake, patch):
    selector = FlashSelector()
    fake.reply.update(patch)
    with pytest.raises(RuntimeError) as caught:
        selector("G", SYSTEM["G"], _BODY)
    assert len(fake.attempts) == len(selector.records) == 1
    record = selector.records[0]
    assert record["arm"] == "G" and record["error"]
    assert all(s not in dump(record) + str(caught.value) for s in ("secret", "小站", "direct", "text"))
    assert caught.value.__context__ is None
    assert fake.events == ["balance", "open", "send", "close"]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("reply", None),
        ("reply", b"SZE:{"),
        ("reply", TimeoutError("secret")),
        ("send_error", BrokenPipeError("secret")),
    ],
)
def test_interrupted_attempt_recorded_once(fake, field, value):
    setattr(fake, field, value)
    selector = FlashSelector()
    with pytest.raises(RuntimeError):
        selector("G", SYSTEM["G"], _BODY)
    assert len(selector.records) == len(fake.attempts) == 1
    assert selector.records[0]["error"] == (
        "timeout" if isinstance(value, TimeoutError) else "transport"
    )
    assert fake.events[-1] == "close"
