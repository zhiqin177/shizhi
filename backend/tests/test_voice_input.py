"""Desktop voice routing. Fabricated PCM and credentials. Never access a real microphone."""

import asyncio
import base64
import stat
from types import SimpleNamespace
from uuid import uuid4

import pytest
from conftest import ORIGIN, PREFIX, FakeAccounts, open_client, save, sign_in
from library_support import call
from test_metered_controls import change
from test_qwen_turns import configured
from test_voice_permissions import enable, encoded, wave

from app.core.errors import AppError
from app.main import create_app
from app.services import voice_input
from app.tools import providers, qwen_voice, voice_sample
from app.tools.accounts import check_dispatch

PATH = "settings/voice/input"
RECORD = "reading/voice/input"
FIXED = "https://aihubmix.com/v1"
MODEL = "fixture-audio"


def deny(*args, **kwargs):
    pytest.fail("unexpected provider, recording or operating system call")


@pytest.fixture(autouse=True)
def guarded(monkeypatch):
    monkeypatch.setattr(voice_sample, "sample", lambda: encoded(wave(8000)))
    monkeypatch.setattr(qwen_voice, "run", deny)
    monkeypatch.setattr(providers, "transcribe_audio", deny)


def prefer(s, engine="api", name=MODEL):
    return dict(
        revision=s["revision"],
        config_revision=s["config_revision"],
        preferred=engine,
        model=name,
        confirm=True,
        accept_metered=engine != "local",
        request_id=uuid4().hex,
    )


def request(s, mic, **updates):
    return (
        dict(
            revision=mic["revision"],
            selection=s["revision"],
            config_revision=s["config_revision"],
            engine=s["effective"],
            model=s["model"],
            confirm=True,
            accept_metered=True,
            request_id=uuid4().hex,
            wav=encoded(wave()),
        )
        | updates
    )


def api(user, monkeypatch):
    mic = enable(user)
    assert save(user).status_code == 200
    change(user, call(user, "settings"), True)
    calls = []

    async def recognize(model, wav, cfg, stats):
        check_dispatch()
        assert cfg.api_key == "sample-value" and model == MODEL
        calls.append(len(base64.b64decode(wav)) - 44)
        return providers.Reply(voice_sample.PHRASE if len(calls) == 1 else " 南边的  小桥。 ", stats)

    monkeypatch.setattr(providers, "transcribe_audio", recognize)
    monkeypatch.setattr(user.state.mac_speech, "run", deny)
    selected = call(user, PATH, "PUT", **prefer(call(user, PATH)))
    assert selected["verified"] and selected["model"] == selected["api_model"] == MODEL
    assert selected["effective"] == "api" and calls == [8000]
    return selected, mic, calls


def test_defaults_are_local_and_do_not_discover_or_grant(user):
    user.client.headers["origin"] = ORIGIN
    first = call(user, PATH)
    assert first["preferred"] == first["effective"] == "local" and not first["verified"]
    assert not first["metered_allowed"] and not first["api_ready"] and not first["qwen_ready"]
    assert not call(user, "settings/voice")["enabled"] and not user.accounts.calls
    call(user, PATH, "PUT", 409, **prefer(first))
    assert save(user).status_code == 200
    second = call(user, PATH)
    assert second["api_ready"] and second["effective"] == "local"
    call(user, PATH, "PUT", 409, **prefer(second))
    assert not call(user, "settings/voice")["enabled"] and not user.calls


def test_only_authenticated_local_desktop_and_no_alternate_endpoint(context):
    c = context.client
    assert c.get(PREFIX + PATH).status_code == 401
    sign_in(c)
    pref = prefer(call(context, PATH), "local", "")
    for headers in (
        {"origin": "https://bad.invalid"},
        {"origin": ORIGIN, "sec-fetch-site": "cross-site"},
        {"origin": ORIGIN, "X-Shizhi-Action": ""},
        {},
    ):
        assert c.put(PREFIX + PATH, json=pref, headers=headers).status_code == 403
    c.headers["origin"] = ORIGIN
    call(context, PATH, "PUT", 422, **pref, host="elsewhere")
    assert call(context, PATH)["revision"] == pref["revision"]


def test_only_verified_and_explicit_provider_can_become_active(user, monkeypatch):
    user.client.headers["origin"] = ORIGIN
    save(user)
    change(user, call(user, "settings"), True)
    before = call(user, PATH)
    action = prefer(before)
    call(user, PATH, "PUT", 403, **dict(action, accept_metered=False))
    call(user, PATH, "PUT", 422, **dict(action, confirm=False))

    async def irrelevant(model, wav, cfg, stats):
        return providers.Reply("这是一段非转写的回答。", stats)

    monkeypatch.setattr(providers, "transcribe_audio", irrelevant)
    assert call(user, PATH, "PUT", 422, **action)["error"]["code"] == "voice_test_failed"
    call(user, PATH, "PUT", 409, **action)
    assert call(user, PATH) == before and not call(user, "settings/voice")["enabled"]


def test_real_setting_shape_and_single_request_receipt_persist_after_reopen(paths, monkeypatch):
    app = create_app(paths, accounts=FakeAccounts())
    with open_client(app) as client:
        sign_in(client)
        user = SimpleNamespace(client=client, state=app.state, paths=paths)
        setting, mic, calls = api(user, monkeypatch)
        payload = request(setting, mic, wav=encoded(wave(640000)))
        result = call(user, RECORD, "POST", **payload)
        assert (
            result["engine"] == "api" and not result["fallback"] and result["text"] == "南边的 小桥。"
        )
        call(user, RECORD, "POST", 409, **payload)
        assert calls == [8000, 640000]
        path = user.paths.data / voice_input._FILENAME
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert not any(x in path.read_text() for x in ("sample-value", payload["wav"], result["text"]))
    # Close the first holder before reopening this data directory in another app.
    app = create_app(paths, accounts=FakeAccounts())
    with open_client(app) as other:
        other.headers["origin"] = ORIGIN
        sign_in(other)
        assert other.get(PREFIX + PATH).json() == setting
        assert other.post(PREFIX + RECORD, json=payload).status_code == 409
    assert calls == [8000, 640000]


@pytest.mark.parametrize(
    ("key", "value", "status"),
    [
        ("engine", "qwen", 409),
        ("model", "another", 409),
        ("selection", "a" * 32, 409),
        ("config_revision", "a" * 32, 409),
        ("accept_metered", False, 403),
        ("confirm", False, 422),
        ("wav", encoded(wave(3000)), 422),
        ("wav", "a" * 80, 422),
        ("wav", encoded(wave(640002)), 422),
        ("wav", encoded(wave(4000)[:44] + b"\0" * 4000), 422),
    ],
)
def test_bad_route_invalid_audio_and_missing_consent_make_no_call(
    user, monkeypatch, key, value, status
):
    s, mic, calls = api(user, monkeypatch)
    call(user, RECORD, "POST", status, **request(s, mic, **{key: value}))
    assert calls == [8000]


@pytest.mark.parametrize("why", ["metered", "route", "mic", "credential"])
def test_settings_changes_close_a_started_dictation(user, monkeypatch, why):
    s, mic, calls = api(user, monkeypatch)
    if why == "metered":
        change(user, call(user, "settings"), False)
    elif why == "route":
        call(user, PATH, "PUT", **prefer(s, "local", ""))
    elif why == "mic":
        call(user, "settings/voice", "PUT", enabled=False, revision=mic["revision"], confirm=True)
    else:
        assert save(user, api_key="changed-fixture").status_code == 200
    call(user, RECORD, "POST", 403 if why == "mic" else 409, **request(s, mic))
    if why != "mic":
        assert call(user, PATH)["effective"] == "local"
    assert calls == [8000]


@pytest.mark.parametrize("when", ["before", "after", "failure"])
def test_revoke_during_request_discards_late_result_and_prevents_fallback(user, monkeypatch, when):
    s, mic, _ = api(user, monkeypatch)

    async def withdrawn(model, wav, cfg, stats):
        call(user, "settings/voice", "PUT", enabled=False, revision=mic["revision"], confirm=True)
        if when == "before":
            check_dispatch()
            pytest.fail("transmission should not start")
        if when == "failure":
            raise TimeoutError
        return providers.Reply("不应交给用户的迟到结果", stats)

    monkeypatch.setattr(providers, "transcribe_audio", withdrawn)
    result = call(user, RECORD, "POST", 403, **request(s, mic))
    assert "迟到结果" not in str(result) and result["error"]["code"] == "voice_off"


@pytest.mark.parametrize("kind", ["timeout", "empty"])
def test_cloud_failure_can_fall_back_only_to_this_mac_once(user, monkeypatch, kind):
    s, mic, _ = api(user, monkeypatch)
    events = []

    async def unavailable(*args):
        events.append("api")
        if kind == "empty":
            return providers.Reply("  ", args[-1])
        raise TimeoutError

    def mac(pcm):
        assert pcm == wave()[44:]
        events.append("local")
        return "本地结果"

    monkeypatch.setattr(providers, "transcribe_audio", unavailable)
    monkeypatch.setattr(user.state.mac_speech, "run", mac)
    result = call(user, RECORD, "POST", **request(s, mic))
    assert result["engine"] == "local" and result["fallback"] and result["text"] == "本地结果"
    assert events == ["api", "local"]

    def absent(pcm):
        raise AppError("voice_unavailable", "不可用。", 503)

    monkeypatch.setattr(user.state.mac_speech, "run", absent)
    assert (
        call(user, RECORD, "POST", 503, **request(s, mic))["error"]["code"] == "voice_fallback_failed"
    )


def test_unsafe_transcript_is_not_an_excuse_to_repeat(user, monkeypatch):
    s, mic, _ = api(user, monkeypatch)

    async def unsafe(model, wav, cfg, stats):
        return providers.Reply("token: fixture-value", stats)

    monkeypatch.setattr(providers, "transcribe_audio", unsafe)
    response = call(user, RECORD, "POST", 422, **request(s, mic))
    assert "fixture-value" not in str(response)


def test_qwen_uses_only_dedicated_configuration_and_checked_pcm(user, monkeypatch):
    _, mic = configured(user)
    sizes = []

    def transport(kind, key, payload, check):
        check()
        assert kind == "transcribe" and key == user.state.config.read().qwen_key
        sizes.append(len(base64.b64decode(payload)))
        return {"text": voice_sample.PHRASE}

    monkeypatch.setattr(qwen_voice, "run", transport)
    s = call(user, PATH, "PUT", **prefer(call(user, PATH), "qwen", voice_input.QWEN))
    assert s["qwen_ready"] and not s["api_ready"] and s["effective"] == "qwen"
    result = call(user, RECORD, "POST", **request(s, mic))
    assert result["engine"] == "qwen" and not result["fallback"] and sizes == [8000, 16000]


@pytest.mark.parametrize(
    ("url", "ips", "accepted"),
    [
        (FIXED, ["198.18.10.1"], True),
        (FIXED, ["8.8.8.8"], True),
        (FIXED, [], False),
        (FIXED, ["198.18.10.1", "198.19.10.1"], False),
        (FIXED, ["198.18.10.1", "8.8.8.8"], False),
        (FIXED, ["127.0.0.1"], False),
        (FIXED, ["169.254.10.1"], False),
        (FIXED, ["192.168.0.4"], False),
        (FIXED, ["::1"], False),
        (FIXED, ["8.8.8.8", "10.1.1.1"], False),
        (FIXED + "x", ["198.18.10.1"], False),
        ("https://aihubmix.com.example.org/v1", ["198.18.10.1"], False),
    ],
)
def test_only_named_connector_pins_unmixed_virtual_mapping(monkeypatch, url, ips, accepted):
    async def resolve():
        async def fake(*a, **kw):
            return [(0, 0, 0, "", (ip, 443)) for ip in ips]

        monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", fake)
        if accepted:
            assert await providers.composer_address(url) == (
                f"https://{ips[0]}/v1/chat/completions",
                "aihubmix.com",
                "aihubmix.com",
            )
            if ips[0].startswith("198."):
                with pytest.raises(providers.ProviderError):
                    await providers.api_address(url)
        else:
            with pytest.raises(providers.ProviderError):
                await providers.composer_address(url)

    asyncio.run(resolve())
