"""Local protocol checks. No real microphone, credential, account or network."""

import pytest
from conftest import ORIGIN
from library_support import call
from test_metered_controls import change
from test_voice_permissions import enable, encoded, wave

from app.core.config import Config
from app.core.errors import AppError
from app.tools import qwen_voice

SET = "settings/voice/qwen"
ROOT = "reading/voice/qwen/"
FAKE = "isolated-voice-fixture"


@pytest.fixture(autouse=True)
def block(monkeypatch):
    def deny(*args):
        pytest.fail("unexpected model call")

    monkeypatch.setattr(qwen_voice, "run", deny)


def configured(user):
    mic = enable(user)
    current = call(user, SET)
    assert not current["enabled"] and not current["has_key"]
    change(user, current, True)
    return call(
        user, SET, "PUT", revision=call(user, SET)["revision"], key=FAKE, enabled=True, confirm=True
    ), mic


def offer(user, s, mic=None, status=200):
    extra = (
        dict(kind="transcribe", microphone=mic["revision"], wav=encoded(wave(640000)))
        if mic
        else dict(kind="speak", text="虚构的专业术语。")
    )
    return call(user, ROOT + "preview", "POST", status, revision=s["revision"], **extra)


def send(user, item, status=200, paid=True):
    return call(
        user, ROOT + "confirm", "POST", status, id=item["id"], confirm=True, accept_metered=paid
    )


def test_off_defaults_no_leak_restart_and_separate_charge(user):
    user.client.headers["origin"] = ORIGIN
    s = call(user, SET)
    offer(user, s, status=403)
    call(user, SET, "PUT", 422, revision=s["revision"], enabled=True, confirm=True)
    result = call(user, SET, "PUT", revision=s["revision"], enabled=True, key=FAKE, confirm=True)
    assert result["has_key"] and FAKE not in str(result)
    assert Config(user.state.config.paths).read().qwen_key == FAKE
    assert not user.state.config.read().public.enabled
    offer(user, result, status=403)
    removed = call(
        user, SET, "PUT", revision=result["revision"], enabled=False, clear=True, confirm=True
    )
    assert not removed["has_key"] and not user.state.config.read().qwen_key


@pytest.mark.parametrize("kind", ["speak", "transcribe"])
def test_exact_data_explicit_charge_one_turn(user, kind, monkeypatch):
    s, mic = configured(user)
    item = offer(user, s, mic if kind == "transcribe" else None)
    assert item["milliseconds"] == (20000 if kind == "transcribe" else 0)
    assert "wav" not in item
    send(user, item, 403, False)
    calls = []

    def run(mode, key, value, check):
        check()
        assert key == FAKE and mode == kind
        calls.append(mode)
        if mode == "speak":
            assert value == item["text"]
            return {"audio": encoded(b"\1\1"), "text": value}
        assert value == encoded(wave(640000)[44:])
        return {"text": "这是虚构转写"}

    monkeypatch.setattr(qwen_voice, "run", run)
    result = send(user, item)
    assert bool(result["transcript"]) == (kind == "transcribe")
    assert bool(result["audio"]) == (kind == "speak")
    send(user, item, 409)
    assert calls == [kind]
    assert not user.state.qwen_turns.pending


@pytest.mark.parametrize(
    "mode", ["cancel", "metered", "microphone", "key", "expiry", "another_session"]
)
def test_revoke_change_and_old_ticket_are_blocked(user, mode):
    s, mic = configured(user)
    item = offer(user, s, mic)
    if mode == "cancel":
        call(user, ROOT + "cancel", "POST", id=item["id"])
    if mode == "metered":
        change(user, change(user, s, False), True)
    if mode == "microphone":
        call(user, "settings/voice", "PUT", revision=mic["revision"], confirm=True, enabled=False)
        enable(user)
    if mode == "key":
        call(
            user,
            SET,
            "PUT",
            revision=s["revision"],
            enabled=True,
            key="changed-voice-fixture",
            confirm=True,
        )
    if mode == "expiry":
        user.state.qwen_turns.pending[item["id"]].until = 0
    if mode == "another_session":
        from conftest import sign_in

        sign_in(user.client)
    send(user, item, 409)


@pytest.mark.parametrize(
    "bad",
    [
        {"audio": "AQE=", "text": "改写内容"},
        {"audio": "?", "text": "虚构的专业术语。"},
        {"audio": "AQ==", "text": "虚构的专业术语。"},
        {"text": "无音频"},
    ],
)
def test_untrusted_response(user, bad, monkeypatch):
    s, _ = configured(user)
    monkeypatch.setattr(qwen_voice, "run", lambda *a: bad)
    send(user, offer(user, s), 503)


def test_private_text_and_bad_wav(user):
    s, mic = configured(user)
    for extra in [
        dict(kind="speak", text=FAKE),
        dict(kind="transcribe", wav="invalid", microphone=mic["revision"]),
        dict(kind="transcribe", wav=encoded(wave())),
    ]:
        call(user, ROOT + "preview", "POST", 422, revision=s["revision"], **extra)


def test_revocation_during_use_discards_audio(user, monkeypatch):
    s, _ = configured(user)

    def run(mode, key, value, check):
        change(user, s, False)
        return {"text": value, "audio": "AQE="}

    monkeypatch.setattr(qwen_voice, "run", run)
    send(user, offer(user, s), 409)
    assert not user.state.qwen_turns.pending


def test_runner_no_key_in_command_or_environment(monkeypatch):
    import json

    def spawn(command, **kw):
        assert FAKE not in str(command) and FAKE not in str(kw)

        class Proc:
            returncode = 0

            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def communicate(self, payload, timeout):
                assert json.loads(payload)["key"] == FAKE
                return b'{"text":"fixture"}', b""

            def poll(self):
                return 0

        return Proc()

    monkeypatch.setattr(qwen_voice.subprocess, "Popen", spawn)
    monkeypatch.setattr(qwen_voice.shutil, "which", lambda x: "/example/node")
    assert ORIGINAL("transcribe", FAKE, "x", lambda: True) == {"text": "fixture"}


ORIGINAL = qwen_voice.run


def test_separate_voice_key_and_unchanged_historical_schema(user):
    from app.schemas.contracts import SaveAPI

    s, _ = configured(user)
    cfg = user.state.config
    with pytest.raises(AppError):
        cfg.update(
            SaveAPI(
                revision=s["revision"],
                enabled=True,
                api_key=FAKE,
                base_url="https://fixture.example.com/v1",
                model="fixture-model",
            )
        )
    assert not cfg.read().public.has_key
    schema = user.client.app.openapi()["components"]["schemas"]
    assert {
        "Change",
        "Citation",
        "Lookup",
        "Result",
        "Preview-Input",
        "Preview-Output",
        "QwenChange",
        "CompanionCitation",
    } <= set(schema)
    assert "evidence" in schema["Change"]["properties"] and "key" not in schema["Change"]["properties"]
