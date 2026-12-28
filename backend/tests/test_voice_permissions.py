"""Isolated grants, manufactured samples, no speech engine or real microphone."""

import base64
import json
import struct
import subprocess
from types import SimpleNamespace

import pytest
from conftest import ORIGIN, PREFIX, open_client, sign_in
from library_support import call
from test_research_replay import offline

from app import reader
from app.core.config import OWNER
from app.core.errors import AppError
from app.main import create_app
from app.schemas.voice import SaveVoice
from app.services import voice
from app.tools import voice as native

VOICE = "settings/voice"
TRANSCRIBE = "reading/voice/transcribe"
CHECK = "reading/voice/check"
LEDGER = "reading/space/permissions"


def wave(n=16000):
    return (
        struct.pack(
            "<4sI8sIHHIIHH4sI", b"RIFF", 36 + n, b"WAVEfmt ", 16, 1, 1, 16000, 32000, 2, 16, b"data", n
        )
        + b"\x11" * n
    )


def encoded(raw):
    return base64.b64encode(raw).decode("ascii")


def enable(user):
    user.client.headers["origin"] = ORIGIN
    current = call(user, VOICE)
    return call(user, VOICE, "PUT", revision=current["revision"], confirm=True, enabled=True)


def form(setting):
    return dict(revision=setting["revision"], confirm=True)


@pytest.fixture(autouse=True)
def no_process(monkeypatch):
    def forbidden(*a, **kw):
        pytest.fail("Speech binaries and real models are never invoked here")

    monkeypatch.setattr(native, "build_worker", forbidden)
    monkeypatch.setattr(native, "_run", forbidden)


def test_settings_start_off_and_are_not_provider_or_browser_authorization(user):
    before = call(user, "settings")
    initial = call(user, VOICE)
    assert not initial["enabled"] and initial["schema_version"] == "voice.local.v1"
    assert not (user.paths.data / voice._FILENAME).exists()
    new = enable(user)
    assert new["enabled"] and new["revision"] != initial["revision"]
    assert call(user, "settings") == before
    ledger = call(user, LEDGER)
    assert any(r["key"] == "recording" for r in ledger["allowed"])
    assert {"upload", "phone_write"} <= {r["key"] for r in ledger["blocked"]}
    call(user, VOICE, "PUT", 409, **form(initial), enabled=False)
    assert call(user, VOICE) == new
    assert not user.calls and not user.accounts.calls


def test_restart_and_aba_revocation(paths):
    with offline(paths) as u:
        first = enable(u)
    with offline(paths) as u:
        u.client.headers["origin"] = ORIGIN
        assert call(u, VOICE) == first
        old = call(u, VOICE, "PUT", **form(first), enabled=False)
        assert not old["enabled"]
        call(u, TRANSCRIBE, "POST", 403, **form(first), wav=encoded(wave()))
    with offline(paths) as u:
        assert call(u, VOICE) == old
        new = enable(u)
        assert new["revision"] != first["revision"]
        call(u, CHECK, "POST", 409, **form(first))
        call(u, TRANSCRIBE, "POST", 409, **form(first), wav=encoded(wave()))


@pytest.mark.parametrize("endpoint", [VOICE, CHECK, TRANSCRIBE])
def test_login_and_demo_guard(paths, endpoint):
    with open_client(create_app(paths)) as client:
        client.headers["origin"] = ORIGIN
        method = "PUT" if endpoint == VOICE else "POST"
        assert client.request(method, PREFIX + endpoint, json={}).status_code == 401
    with open_client(create_app(paths, demonstration=True)) as client:
        sign_in(client)
        client.headers["origin"] = ORIGIN
        assert client.get(PREFIX + VOICE).status_code == 403
        assert client.request(method, PREFIX + endpoint, json={}).status_code == 403


def test_origin_action_and_path_are_mandatory(user):
    value = {**form(call(user, VOICE)), "enabled": True}
    call(user, VOICE, "PUT", 403, **value)
    user.client.headers["origin"] = "http://localhost:43112"
    call(user, VOICE, "PUT", 403, **value)
    user.client.headers["origin"] = ORIGIN
    call(user, VOICE + "?x=1", "PUT", 403, **value)
    user.client.headers["sec-fetch-site"] = "same-site"
    call(user, VOICE, "PUT", 403, **value)
    user.client.headers["sec-fetch-site"] = "same-origin"
    user.client.headers.pop("x-shizhi-action")
    call(user, VOICE, "PUT", 403, **value)
    assert not call(user, VOICE)["enabled"]


@pytest.mark.parametrize("bad", [False, None, 1, "true", 0])
def test_cannot_opt_in_without_exact_confirmation(user, bad):
    user.client.headers["origin"] = ORIGIN
    row = call(user, VOICE)
    call(user, VOICE, "PUT", 422, revision=row["revision"], enabled=True, confirm=bad)
    assert call(user, VOICE) == row


@pytest.mark.parametrize("extra", [{"enabled": 1}, {"send": True}, {"owner": "other"}, {"api": "text"}])
def test_invalid_writes_rejected(user, extra):
    user.client.headers["origin"] = ORIGIN
    payload = {**form(call(user, VOICE)), "enabled": True, **extra}
    call(user, VOICE, "PUT", 422, **payload)
    assert not call(user, VOICE)["enabled"]


def test_consent_is_owner_local_and_never_follows_links(user, tmp_path):
    row = enable(user)
    p = user.paths.data / voice._FILENAME
    assert p.stat().st_mode & 0o777 == 0o600
    assert json.loads(p.read_text()) == row
    with pytest.raises(AppError):
        voice.change(user.state.config, "someone-else", SaveVoice(**form(row), enabled=False))
    protected = tmp_path / "other"
    p.rename(protected)
    p.symlink_to(protected)
    call(user, VOICE, "GET", 503)
    call(user, VOICE, "PUT", 503, **form(row), enabled=False)
    assert any(a["key"] == "recording" for a in call(user, LEDGER)["blocked"])
    assert json.loads(protected.read_text()) == row


def test_closed_before_worker(user):
    user.client.headers["origin"] = ORIGIN
    cfg = call(user, VOICE)
    call(user, CHECK, "POST", 403, **form(cfg))
    call(user, TRANSCRIBE, "POST", 403, **form(cfg), wav=encoded(wave()))


@pytest.mark.parametrize("size", [3200, 32000, 640000])
def test_canonical_short_speech_yields_a_draft_only(user, monkeypatch, size):
    cfg = enable(user)
    samples = wave(size)
    seen = []
    word = "虚构主题的原文怎么说？"

    def mac(raw):
        seen.append(raw)
        return "ready" if raw is None else word

    monkeypatch.setattr(user.state.mac_speech, "run", mac)
    assert call(user, CHECK, "POST", **form(cfg)) == {
        "revision": cfg["revision"],
        "engine": "mac-local",
    }
    payload = call(user, TRANSCRIBE, "POST", **form(cfg), wav=encoded(samples))
    assert payload == {"revision": cfg["revision"], "text": word, "engine": "mac-local"}
    assert seen == [None, samples[44:]]
    assert not user.calls and not user.accounts.calls
    assert call(user, "reading/space/sessions")["items"] == []
    for p in user.paths.data.rglob("*"):
        if p.is_file():
            contents = p.read_bytes()
            assert word.encode() not in contents
            assert samples not in contents


@pytest.mark.parametrize("index", [0, 4, 8, 12, 16, 20, 22, 24, 28, 32, 34, 36, 40])
def test_spoofed_recordings_and_metadata_are_rejected(user, index):
    data = bytearray(wave())
    data[index] ^= 1
    call(user, TRANSCRIBE, "POST", 422, **form(enable(user)), wav=encoded(data))


def test_duration_encoding_and_shape(user):
    payload = form(enable(user))
    for bad in (
        "m" * 64,
        "-" * 64,
        encoded(wave(63)),
        encoded(wave(640002)),
        encoded(wave() + b"extra"),
        encoded(wave()[:44] + bytes(16000)),
    ):
        call(user, TRANSCRIBE, "POST", 422, **payload, wav=bad)
    call(user, TRANSCRIBE, "POST", 422, **payload, wav=encoded(wave()), filename="other")
    call(user, TRANSCRIBE, "POST", 413, **payload, wav="x" * 854000)
    call(user, CHECK, "POST", 413, **payload, wav="x" * 8500)


@pytest.mark.parametrize(
    "text",
    ["", "   ", "secret=fictionalVALUE", "密钥：虚构短值", "token:dummy", "\x01abc", "字" * 1025],
)
def test_unsafe_or_empty_output_not_returned(user, monkeypatch, text):
    monkeypatch.setattr(user.state.mac_speech, "run", lambda _: text)
    result = call(user, TRANSCRIBE, "POST", 422, **form(enable(user)), wav=encoded(wave()))
    if text.strip():
        assert text not in str(result)


@pytest.mark.parametrize("event", ["close", "close-and-open", "session"])
def test_late_results_suppressed_on_revoke(user, monkeypatch, event):
    cfg = enable(user)

    def late(_):
        if event == "session":
            assert user.client.request("DELETE", PREFIX + "session", json={}).status_code == 200
        else:
            off = voice.change(user.state.config, OWNER, SaveVoice(**form(cfg), enabled=False))
            if event == "close-and-open":
                voice.change(
                    user.state.config,
                    OWNER,
                    SaveVoice(revision=off.revision, confirm=True, enabled=True),
                )
        return "不应出现这段文字"

    monkeypatch.setattr(user.state.mac_speech, "run", late)
    response = call(
        user,
        TRANSCRIBE,
        "POST",
        {"close": 403, "close-and-open": 409, "session": 401}[event],
        **form(cfg),
        wav=encoded(wave()),
    )
    assert "不应出现" not in str(response)


@pytest.mark.parametrize("raw", [b'{"text":4}', b'{"text":"hi","x":1}', b"bad", b"[]"])
def test_worker_protocol_validation(monkeypatch, raw):
    monkeypatch.setattr(native, "build_worker", lambda _: "fake")
    monkeypatch.setattr(native, "_run", lambda *_: raw)
    worker = native.MacSpeech()
    try:
        with pytest.raises(AppError) as exc:
            worker.run(b"12")
        assert exc.value.status == 503
    finally:
        worker.close()


def test_no_retries_or_command_errors_in_result(monkeypatch):
    sent = []
    monkeypatch.setattr(native, "build_worker", lambda _: "unused")

    def run(*args):
        sent.append(args[0])
        raise subprocess.TimeoutExpired(["local_only"], 1)

    monkeypatch.setattr(native, "_run", run)
    worker = native.MacSpeech()
    try:
        with pytest.raises(AppError) as exc:
            worker.run(b"12")
        assert exc.value.status == 503
        assert "local_only" not in exc.value.message and len(sent) == 1
    finally:
        worker.close()


def test_reader_never_exposes_desktop_voice(user, tmp_path, monkeypatch):
    for name in ("index.html", "assets/reader.js", "assets/reader.css"):
        path = tmp_path / "build" / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(b"mock")
    monkeypatch.setattr(reader, "READER", tmp_path / "build")
    endpoint = SimpleNamespace(origin=ORIGIN, mode="local")
    for formal in (True, False):
        with open_client(
            reader.reader_app(user.state.db, endpoint, lambda: 0, formal=formal)
        ) as client:
            client.headers["origin"] = ORIGIN
            asset = "reader.js" if formal else "reading.js"
            assert "microphone=()" in client.get("/assets/" + asset).headers["permissions-policy"]
            policy = client.get("/").headers["permissions-policy"]
            assert ("microphone=(self)" in policy) is formal
            assert "camera=()" in policy and "geolocation=()" in policy
            assert client.get(PREFIX + VOICE).status_code == 404
            assert client.post(PREFIX + TRANSCRIBE, json={}).status_code == 404
