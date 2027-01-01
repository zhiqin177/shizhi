"""Speech from service selection to dispatch. All credentials, messages and WAVs are invented."""

import json
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
import pytest
from conftest import ORIGIN
from library_support import call
from test_metered_controls import change
from test_qwen_turns import ROOT, configured, offer, send
from test_voice_input import PATH, RECORD, prefer, request
from test_voice_permissions import enable, encoded, wave

from app.services import voice_hub
from app.tools import providers, qwen_voice, voice_audio, voice_sample

HUB = "settings/model-hub"
OUT = "settings/voice/output"
ASR = "qwen3-asr-flash"
TTS = "qwen3-tts-flash"
SYNTHETIC = b"\x0a\x11\x05\xeb" * 1800
SENTENCE = "虚构的试读文字。"
MOCK_URL = "https://speech.example.com/v1"
INPUT = "voice_input"
OUTPUT = "voice_output"


def deny(*args, **kwargs):
    pytest.fail("unexpected real audio or network call")


@pytest.fixture(autouse=True)
def audio_off(monkeypatch):
    monkeypatch.setattr(voice_sample, "sample", lambda: encoded(wave(8000)))
    monkeypatch.setattr(qwen_voice, "run", deny)
    monkeypatch.setattr(providers, "composer_address", deny)


def with_transport(monkeypatch, callback):
    client = httpx.AsyncClient

    async def address(base):
        authority = urlsplit(base).netloc
        assert base in {
            MOCK_URL,
            voice_audio.BEIJING,
            "https://aihubmix.com/v1",
            "https://ark.cn-beijing.volces.com/api/v3",
        }
        return base.replace(authority, "192.0.2.11") + "/chat/completions", authority, authority

    def fake(**kwargs):
        assert kwargs["trust_env"] is kwargs["follow_redirects"] is False
        return client(transport=httpx.MockTransport(callback), **kwargs)

    monkeypatch.setattr(providers, "composer_address", address)
    monkeypatch.setattr(httpx, "AsyncClient", fake)


def bind(user, service, tasks):
    base = voice_audio.BEIJING if service == "bailian" else MOCK_URL
    hub = call(user, HUB)
    name = "synthetic-" + service + "-credential"
    result = call(
        user,
        HUB + "/service",
        "PUT",
        revision=hub["revision"],
        service=service,
        base_url=base,
        api_key=name,
        enabled=True,
        clear=False,
        confirm=True,
        manual=[{"id": m, "task": t} for t, m in tasks],
    )
    assert name not in str(result)
    return result


def verify(user, service, task, model, status=200, paid=True):
    return call(
        user,
        HUB + "/verify",
        "POST",
        status,
        revision=call(user, HUB)["revision"],
        service=service,
        model=model,
        task=task,
        confirm=True,
        request_id=uuid4().hex,
        accept_metered=paid,
    )


def choose(user, *items, status=200):
    return call(
        user,
        HUB + "/choices",
        "PUT",
        status,
        revision=call(user, HUB)["revision"],
        items=[{"task": t, "service": s, "model": m} for t, s, m in items],
        confirm=True,
    )


def preview(user, route, status=200, text=SENTENCE):
    return call(
        user,
        ROOT + "preview",
        "POST",
        status,
        revision=route["revision"],
        output=route,
        kind="speak",
        text=text,
    )


def stream(frames):
    return b"\n\n".join(
        b"data:"
        + json.dumps(
            {
                "request_id": tag,
                "output": {"audio": {"data": body, "url": url}, "finish_reason": reason},
            }
        ).encode()
        for tag, body, url, reason in frames
    )


CHUNK = ("mock", encoded(SYNTHETIC), "", None)
STOP = ("mock", "", "https://irrelevant.example.com/signed", "stop")


def check_request(req, service):
    assert req.method == "POST" and req.url.host == "192.0.2.11"
    authority = urlsplit(voice_audio.BEIJING if service == "bailian" else MOCK_URL).netloc
    assert req.headers["host"] == req.extensions["sni_hostname"] == authority
    assert req.headers["Authorization"] == f"Bearer synthetic-{service}-credential"
    assert req.headers["accept-encoding"] == "identity"


def begin(user):
    user.client.headers["origin"] = ORIGIN
    change(user, call(user, "settings"), True)


def test_bailian_separate_speech_proofs_without_microphone_or_url_download(user, monkeypatch):
    begin(user)
    recorded = []

    def respond(req):
        check_request(req, "bailian")
        body = json.loads(req.content)
        recorded.append(body["model"])
        if body["model"] == ASR:
            assert req.url.path == "/compatible-mode/v1/chat/completions"
            expected = encoded(wave(8000 if len(recorded) == 1 else 16000))
            assert body["messages"] == [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "input_audio",
                            "input_audio": {"data": "data:audio/wav;base64," + expected},
                        }
                    ],
                }
            ]
            assert not body["stream"] and not body["asr_options"]["enable_itn"]
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "finish_reason": "stop",
                            "message": {
                                "content": voice_sample.PHRASE
                                if len(recorded) == 1
                                else "虚构的语音输入。"
                            },
                        }
                    ]
                },
            )
        assert req.url.path == voice_audio.SYNTHESIS
        assert req.headers["X-DashScope-SSE"] == "enable"
        assert body == {
            "model": TTS,
            "input": {
                "text": voice_sample.PHRASE if len(recorded) == 2 else SENTENCE,
                "voice": "Cherry",
                "language_type": "Chinese",
            },
        }
        return httpx.Response(
            200,
            headers={"Content-Type": "text/event-stream; charset=utf-8"},
            content=stream([CHUNK, STOP]),
        )

    with_transport(monkeypatch, respond)
    bind(user, "bailian", [(INPUT, ASR), (OUTPUT, TTS)])
    assert call(user, PATH)["effective"] == call(user, OUT)["service"] == "local"
    verify(user, "bailian", INPUT, ASR, 409, False)
    assert not recorded
    verify(user, "bailian", INPUT, ASR)
    choose(user, (OUTPUT, "bailian", TTS), status=409)
    verify(user, "bailian", OUTPUT, TTS)
    assert recorded == [ASR, TTS] and call(user, OUT)["service"] == "local"
    choose(user, (INPUT, "bailian", ASR), (OUTPUT, "bailian", TTS))
    route = call(user, OUT)
    assert (route["service"], route["model"], route["target"], route["legacy"]) == (
        "bailian",
        TTS,
        voice_audio.BEIJING,
        False,
    )
    item = preview(user, route)
    send(user, item, 403, False)
    assert recorded == [ASR, TTS] and not call(user, "settings/voice")["enabled"]
    assert send(user, item)["audio"] == encoded(SYNTHETIC)
    send(user, item, 409)
    mic = enable(user)
    selected = call(user, PATH)
    assert selected["effective"] == "api" and selected["model"] == ASR
    result = call(user, RECORD, "POST", **request(selected, mic))
    assert result["text"] == "虚构的语音输入。" and not result["fallback"]
    assert recorded == [ASR, TTS, TTS, ASR]


@pytest.mark.parametrize(
    "service,model,task,expected",
    [
        ("bailian", ASR, INPUT, True),
        ("bailian", ASR, OUTPUT, False),
        ("bailian", TTS, INPUT, False),
        ("bailian", TTS, OUTPUT, True),
        ("bailian", voice_hub.REALTIME, INPUT, True),
        ("bailian", voice_hub.REALTIME, OUTPUT, True),
        ("bailian", "qwen3-tts-flash-realtime", OUTPUT, False),
        ("bailian", "qwen3-asr-flash-realtime", INPUT, False),
        ("bailian", "qwen3-tts-flash-2026-01-08", OUTPUT, True),
        ("aihubmix", voice_hub.REALTIME, INPUT, False),
        ("aihubmix", "xiaomi-mimo-v2.6-flash-free", INPUT, True),
        ("aihubmix", "openai/gpt-4o-mini-transcribe", INPUT, True),
        ("aihubmix", "gpt-4o-mini-tts", OUTPUT, True),
        ("custom", "tts-1", OUTPUT, True),
        ("custom", "tts-1", INPUT, False),
        ("custom", "whisper-1", INPUT, True),
        ("custom", "whisper-1", OUTPUT, False),
        ("custom", ASR, INPUT, False),
        ("custom", voice_hub.REALTIME, OUTPUT, False),
        ("custom", "gpt-4o", OUTPUT, False),
        ("ark", "unknown-audio", INPUT, False),
    ],
)
def test_known_protocol_only(service, model, task, expected):
    target = {"bailian": voice_audio.BEIJING, "aihubmix": voice_hub.AIHUBMIX}.get(service, MOCK_URL)
    assert voice_hub.supports(service, model, task, base_url=target) is expected


@pytest.mark.parametrize(
    "frames",
    [
        [CHUNK],
        [STOP],
        [CHUNK, CHUNK],
        [CHUNK, STOP, CHUNK],
        [CHUNK, ("alien", "", "", "stop")],
        [("mock", "%", "", None), STOP],
        [("mock", encoded(bytes(6400)), "", None), STOP],
        [("mock", encoded(b"\x01" * 5001), "", None), STOP],
        [CHUNK, ("mock", "", "", "length")],
    ],
)
def test_partial_cross_request_silent_or_malformed_speech_rejected(frames):
    with pytest.raises(providers.ProviderError):
        voice_audio.dashscope_audio(stream(frames))


def test_compatible_audio_wav_and_pcm_no_implicit_billing_or_fallback(user, monkeypatch):
    begin(user)
    seen = []

    def respond(req):
        check_request(req, "custom")
        seen.append(req.url.path)
        if req.url.path == "/v1/audio/transcriptions":
            assert req.headers["content-type"].startswith("multipart/form-data;")
            assert b'name="model"\r\n\r\nwhisper-1\r\n' in req.content
            assert b'filename="voice.wav"' in req.content and wave(8000) in req.content
            return httpx.Response(200, json={"text": voice_sample.PHRASE})
        assert req.url.path == "/v1/audio/speech"
        assert json.loads(req.content) == {
            "model": "tts-1",
            "input": voice_sample.PHRASE if len(seen) == 2 else SENTENCE,
            "voice": "alloy",
            "response_format": "pcm",
        }
        return httpx.Response(200, headers={"Content-Type": "audio/pcm"}, content=SYNTHETIC)

    with_transport(monkeypatch, respond)
    bind(user, "custom", [(INPUT, "whisper-1"), (OUTPUT, "tts-1")])
    verify(user, "custom", INPUT, "whisper-1")
    verify(user, "custom", OUTPUT, "tts-1")
    choose(user, (INPUT, "custom", "whisper-1"), (OUTPUT, "custom", "tts-1"))
    before = call(user, PATH)
    item = preview(user, call(user, OUT))
    assert send(user, item)["audio"] == encoded(SYNTHETIC)
    assert seen == ["/v1/audio/transcriptions", "/v1/audio/speech", "/v1/audio/speech"]
    call(user, PATH, "PUT", 409, **prefer(before, "local", ""))
    assert call(user, PATH) == before
    choice = call(user, OUT)
    item = preview(user, choice)
    choose(user, (OUTPUT, "local", "local"))
    assert call(user, OUT)["service"] == "local"
    assert call(user, PATH) == before
    send(user, item, 409)
    preview(user, choice, 409)
    offer(user, call(user, "settings/voice/qwen"), status=409)
    choice = call(user, OUT)
    preview(user, choice, 409)
    assert len(seen) == 3


@pytest.mark.parametrize("code", [401, 403])
def test_auth_failure_is_not_a_model_denial_and_never_retries(user, monkeypatch, code):
    begin(user)
    seen = []

    def reject(req):
        seen.append(req.url.path)
        return httpx.Response(code, json={"error": "synthetic-provider-private-value"})

    with_transport(monkeypatch, reject)
    bind(user, "custom", [(INPUT, "whisper-1"), (OUTPUT, "tts-1")])
    before = call(user, HUB)
    error = verify(user, "custom", OUTPUT, "tts-1", 422)
    assert error["error"]["code"] == "probe_auth" and "synthetic-provider-private-value" not in str(
        error
    )
    result = call(user, HUB)
    assert result == before
    rows = next(r for r in result["services"] if r["id"] == "custom")["models"]
    assert {r["id"]: r["denied"] for r in rows} == {"whisper-1": [], "tts-1": []}
    assert not any(r["verified"] for r in rows) and seen == ["/v1/audio/speech"]
    assert call(user, OUT)["service"] == "local"
    choose(user, (OUTPUT, "custom", "tts-1"), status=409)


@pytest.mark.parametrize(
    "mode", ["redirect", "url", "wrong_type", "wrong_audio", "malformed", "container", "constant"]
)
def test_invalid_or_redirected_result_does_not_confirm_service_or_fetch_link(user, monkeypatch, mode):
    begin(user)
    seen = []

    def reject(req):
        seen.append(req.url.path)
        if mode == "redirect":
            return httpx.Response(302, headers={"Location": "https://do-not-follow.example.org/speech"})
        if mode == "url":
            return httpx.Response(200, json={"url": "https://do-not-follow.example.org/speech"})
        if mode == "wrong_type":
            return httpx.Response(200, headers={"Content-Type": "text/plain"}, content=SYNTHETIC)
        raw = {
            "wrong_audio": b"{}",
            "malformed": bytes(8000),
            "container": wave(8000),
            "constant": b"\x05\x10" * 4000,
        }[mode]
        return httpx.Response(200, headers={"Content-Type": "audio/pcm"}, content=raw)

    with_transport(monkeypatch, reject)
    bind(user, "custom", [(OUTPUT, "tts-1")])
    error = verify(user, "custom", OUTPUT, "tts-1", 422)
    assert error["error"]["code"] == "probe_response"
    assert seen == ["/v1/audio/speech"]
    assert call(user, OUT)["service"] == "local"
    choose(user, (OUTPUT, "custom", "tts-1"), status=409)


def test_new_choice_and_dedicated_realtime_keys_do_not_cross_or_revive_after_revoke(user, monkeypatch):
    from test_qwen_turns import FAKE

    legacy, mic = configured(user)
    calls = []

    def run(kind, key, value, check):
        check()
        calls.append((kind, key == FAKE))
        if key != FAKE:
            assert key == "synthetic-bailian-credential"
        if kind == "transcribe":
            return {"text": voice_sample.PHRASE}
        return {"text": value, "audio": encoded(SYNTHETIC)}

    monkeypatch.setattr(qwen_voice, "run", run)
    assert call(user, OUT)["legacy"]
    send(user, offer(user, legacy))
    bind(user, "bailian", [(INPUT, voice_hub.REALTIME), (OUTPUT, voice_hub.REALTIME)])
    verify(user, "bailian", INPUT, voice_hub.REALTIME)
    choose(user, (OUTPUT, "bailian", voice_hub.REALTIME), status=409)
    verify(user, "bailian", OUTPUT, voice_hub.REALTIME)
    choose(user, (INPUT, "bailian", voice_hub.REALTIME), (OUTPUT, "bailian", voice_hub.REALTIME))
    first_in = call(user, PATH)
    first_out = call(user, OUT)
    assert (
        first_in["effective"] == "qwen"
        and first_out["service"] == "bailian"
        and not first_out["legacy"]
    )
    call(user, RECORD, "POST", **request(first_in, mic))
    send(user, preview(user, first_out))
    # Sending from a stale page cannot bypass the new dispatch or expose either key.
    preview(user, first_out, 422, text=FAKE)
    preview(user, first_out, 422, text="synthetic-bailian-credential")
    offer(user, call(user, "settings/voice/qwen"), mic, status=409)
    offer(user, call(user, "settings/voice/qwen"), status=409)
    pending = preview(user, first_out)
    choose(user, (OUTPUT, "local", "qwen"))
    second_out = call(user, OUT)
    assert second_out["revision"] != first_out["revision"]
    send(user, pending, 409)
    send(user, preview(user, second_out))
    assert calls == [
        ("speak", True),
        ("transcribe", False),
        ("speak", False),
        ("transcribe", False),
        ("speak", False),
        ("speak", True),
    ]
    change(user, call(user, "settings"), False)
    change(user, call(user, "settings"), True)
    assert call(user, OUT)["service"] == call(user, PATH)["effective"] == "local"
    call(user, RECORD, "POST", 409, **request(first_in, mic))
    preview(user, second_out, 409)
    assert len(calls) == 6


@pytest.mark.parametrize("task", [INPUT, OUTPUT])
def test_change_after_request_discards_result_and_no_second_dispatch(user, monkeypatch, task):
    begin(user)
    mic = enable(user)
    model = "whisper-1" if task == INPUT else "tts-1"
    seen = []

    def dispatch(req):
        check_request(req, "custom")
        seen.append(req.url.path)
        if len(seen) == 2:
            choose(user, (task, "local", "local"))
        if task == INPUT:
            return httpx.Response(200, json={"text": voice_sample.PHRASE})
        return httpx.Response(200, headers={"Content-Type": "audio/pcm"}, content=SYNTHETIC)

    with_transport(monkeypatch, dispatch)
    bind(user, "custom", [(task, model)])
    verify(user, "custom", task, model)
    choose(user, (task, "custom", model))
    monkeypatch.setattr(user.state.mac_speech, "run", deny)
    if task == INPUT:
        prior = call(user, PATH)
        call(user, RECORD, "POST", 409, **request(prior, mic))
        call(user, RECORD, "POST", 409, **request(prior, mic))
        assert call(user, PATH)["effective"] == "local"
    else:
        item = preview(user, call(user, OUT))
        send(user, item, 409)
        send(user, item, 409)
        assert not user.state.qwen_turns.pending and call(user, OUT)["service"] == "local"
    assert len(seen) == 2


def test_speech_service_change_after_preview_blocks_old_receipt_and_forgery(user, monkeypatch):
    begin(user)
    requests = []

    def send_pcm(req):
        requests.append(req.url.path)
        return httpx.Response(200, headers={"Content-Type": "audio/pcm"}, content=SYNTHETIC)

    with_transport(monkeypatch, send_pcm)
    bind(user, "custom", [(OUTPUT, "tts-1")])
    verify(user, "custom", OUTPUT, "tts-1")
    choose(user, (OUTPUT, "custom", "tts-1"))
    route = call(user, OUT)
    for forged in (
        {"target": "https://other.example.com/v1"},
        {"service": "aihubmix"},
        {"model": "tts-1-hd"},
        {"legacy": True},
    ):
        preview(user, route | forged, 409)
    item = preview(user, route)
    call(
        user,
        HUB + "/service",
        "PUT",
        revision=call(user, HUB)["revision"],
        service="custom",
        base_url=MOCK_URL,
        api_key="",
        enabled=False,
        clear=False,
        confirm=True,
    )
    assert call(user, OUT)["service"] == "local"
    send(user, item, 409)
    preview(user, route, 409)
    assert len(requests) == 1


def test_missing_or_incorrect_transcript_does_not_verify_input(user, monkeypatch):
    begin(user)
    with_transport(monkeypatch, lambda req: httpx.Response(200, json={"text": "没有正确读出测试句。"}))
    bind(user, "custom", [(INPUT, "whisper-1")])
    response = verify(user, "custom", INPUT, "whisper-1", 422)
    assert response["error"]["code"] == "voice_test_failed"
    choose(user, (INPUT, "custom", "whisper-1"), status=409)
    assert not call(user, "settings/voice")["enabled"]
    assert not call(user, PATH)["verified"]


def test_output_is_desktop_same_origin_only(user):
    user.client.headers["origin"] = "https://unrelated.invalid"
    call(user, OUT, status=403)
    user.client.headers["origin"] = ORIGIN
    call(user, OUT, status=403, model="tts-1")
    user.client.cookies.clear()
    call(user, OUT, status=401)


def test_persisted_separate_services_reopen_with_no_recordings_or_tickets(paths, monkeypatch):
    from types import SimpleNamespace

    from conftest import FakeAccounts, open_client, sign_in

    from app.main import create_app

    calls = []

    def reply(req):
        if req.url.path.endswith("chat/completions"):
            check_request(req, "bailian")
            calls.append(INPUT)
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "finish_reason": "stop",
                            "message": {
                                "content": voice_sample.PHRASE if len(calls) == 1 else "复验输入。"
                            },
                        }
                    ]
                },
            )
        check_request(req, "custom")
        assert req.url.path == "/v1/audio/speech"
        calls.append(OUTPUT)
        return httpx.Response(200, headers={"content-type": "audio/pcm"}, content=SYNTHETIC)

    with_transport(monkeypatch, reply)

    def setup(client):
        sign_in(client)
        client.headers["origin"] = ORIGIN
        return SimpleNamespace(client=client, state=client.app.state)

    with open_client(create_app(paths, accounts=FakeAccounts())) as first:
        actor = setup(first)
        begin(actor)
        bind(actor, "bailian", [(INPUT, ASR)])
        bind(actor, "custom", [(OUTPUT, "tts-1")])
        verify(actor, "bailian", INPUT, ASR)
        verify(actor, "custom", OUTPUT, "tts-1")
        choose(actor, (INPUT, "bailian", ASR), (OUTPUT, "custom", "tts-1"))
        initial_in, initial_out = call(actor, PATH), call(actor, OUT)
        pending = preview(actor, initial_out)
    with open_client(create_app(paths, accounts=FakeAccounts())) as second:
        actor = setup(second)
        assert not actor.state.qwen_turns.pending
        assert call(actor, PATH) == initial_in and call(actor, OUT) == initial_out
        assert calls == [INPUT, OUTPUT]
        send(actor, pending, 409)
        assert send(actor, preview(actor, initial_out))["audio"] == encoded(SYNTHETIC)
        assert not call(actor, "settings/voice")["enabled"]
        mic = enable(actor)
        response = call(actor, RECORD, "POST", **request(initial_in, mic))
        assert response["text"] == "复验输入。" and calls == [INPUT, OUTPUT, OUTPUT, INPUT]


@pytest.mark.parametrize("mode", ["changed_target", "disabled", "resumed_with_different_key"])
def test_after_verification_credential_and_destination_changes_are_not_portable(
    user, monkeypatch, mode
):
    begin(user)
    seen = []

    def valid(req):
        seen.append(req.url.path)
        return httpx.Response(200, headers={"content-type": "audio/pcm"}, content=SYNTHETIC)

    with_transport(monkeypatch, valid)
    bind(user, "custom", [(OUTPUT, "tts-1")])
    verify(user, "custom", OUTPUT, "tts-1")
    choose(user, (OUTPUT, "custom", "tts-1"))
    prior = call(user, OUT)
    item = preview(user, prior)
    cfg = dict(
        base_url=MOCK_URL, service="custom", api_key="", enabled=False, confirm=True, clear=False
    )
    if mode == "changed_target":
        cfg.update(
            base_url="https://other.example.com/v1",
            api_key="other-destination",
            enabled=True,
            manual=[{"id": "tts-1", "task": OUTPUT}],
        )
    saved = call(user, HUB + "/service", "PUT", revision=call(user, HUB)["revision"], **cfg)
    if mode == "resumed_with_different_key":
        cfg.update(
            api_key="other-fixture-credential", enabled=True, manual=[{"id": "tts-1", "task": OUTPUT}]
        )
        saved = call(user, HUB + "/service", "PUT", revision=saved["revision"], **cfg)
    rows = next(service for service in saved["services"] if service["id"] == "custom")["models"]
    assert (
        len(rows) == 1
        and rows[0]["id"] == "tts-1"
        and rows[0]["tasks"] == [OUTPUT]
        and not rows[0]["verified"]
    )
    send(user, item, 409)
    assert call(user, OUT)["service"] == "local"
    choose(user, (OUTPUT, "custom", "tts-1"), status=409)
    assert len(seen) == 1


def test_invalid_sse_payload_or_failed_event_cannot_validate_earlier_frames():
    raw = stream([CHUNK, STOP])
    for bad in (
        b"event:error\n" + raw,
        b"data:{\n" + raw,
        raw.replace(b'{"request_id":', b'{"status_code":403,"request_id":'),
    ):
        with pytest.raises(providers.ProviderError):
            voice_audio.dashscope_audio(bad)


DYNAMIC_INPUT = "s_" + "8" * 32
DYNAMIC_OUTPUT = "s_" + "a" * 32


def dynamic_service(user, service, url, *pairs):
    return call(
        user,
        HUB + "/service",
        "PUT",
        revision=call(user, HUB)["revision"],
        service=service,
        name="虚构语音接口",
        base_url=url,
        api_key="service-key-" + service[-4:],
        enabled=True,
        clear=False,
        confirm=True,
        manual=[{"task": task, "id": model} for task, model in pairs],
    )


@pytest.mark.parametrize("name", ["test-lab/compatible-audio-r1", voice_hub.REALTIME, "unknown-2027"])
def test_two_registered_compatible_providers_can_share_unlisted_name_without_crossing_keys(
    user, monkeypatch, name
):
    begin(user)
    other = "https://other-speech.example.org/openai/v1"
    seen = []

    def compatible(req):
        assert req.method == "POST" and req.url.host == "192.0.2.11"
        assert req.headers["host"] == req.extensions["sni_hostname"]
        if req.url.path == "/v1/audio/transcriptions":
            seen.append(INPUT)
            assert req.headers["host"] == urlsplit(MOCK_URL).hostname
            assert req.headers["authorization"] == "Bearer service-key-8888"
            assert b'name="model"\r\n\r\n' + name.encode() + b"\r\n" in req.content
            return httpx.Response(
                200, json={"text": voice_sample.PHRASE if len(seen) == 1 else "两项相互独立。"}
            )
        seen.append(OUTPUT)
        assert (
            req.url.path == "/openai/v1/audio/speech"
            and req.headers["host"] == urlsplit(other).hostname
        )
        assert req.headers["authorization"] == "Bearer service-key-aaaa"
        assert json.loads(req.content) == {
            "model": name,
            "input": voice_sample.PHRASE if len(seen) == 2 else SENTENCE,
            "voice": "alloy",
            "response_format": "pcm",
        }
        return httpx.Response(200, headers={"Content-Type": "audio/pcm"}, content=SYNTHETIC)

    with_transport(monkeypatch, compatible)

    async def resolve(base):
        assert base in {MOCK_URL, other}
        host = urlsplit(base).netloc
        return base.replace(host, "192.0.2.11") + "/chat/completions", host, host

    monkeypatch.setattr(providers, "composer_address", resolve)
    dynamic_service(user, DYNAMIC_INPUT, MOCK_URL, (INPUT, name))
    dynamic_service(user, DYNAMIC_OUTPUT, other, (OUTPUT, name))
    assert not seen
    verify(user, DYNAMIC_INPUT, INPUT, name)
    choose(user, (OUTPUT, DYNAMIC_OUTPUT, name), status=409)
    verify(user, DYNAMIC_OUTPUT, OUTPUT, name)
    choose(user, (INPUT, DYNAMIC_INPUT, name), (OUTPUT, DYNAMIC_OUTPUT, name))
    source = call(user, PATH)
    destination = call(user, OUT)
    assert source["model"] == destination["model"] == name
    assert source["effective"] == "api" and source["api_target"] == MOCK_URL
    assert destination["service"] == DYNAMIC_OUTPUT and destination["target"] == other
    assert not destination["legacy"] and not source["qwen_ready"]
    assert send(user, preview(user, destination))["audio"] == encoded(SYNTHETIC)
    assert call(user, RECORD, "POST", **request(source, enable(user)))["text"] == "两项相互独立。"
    assert seen == [INPUT, OUTPUT, OUTPUT, INPUT]


def test_registered_official_endpoint_uses_only_its_own_dedicated_transport(user, monkeypatch):
    begin(user)
    log = []

    def realtime(kind, key, value, check):
        check()
        assert key == "service-key-8888"
        log.append(kind)
        return {"text": value, "audio": encoded(SYNTHETIC)}

    monkeypatch.setattr(qwen_voice, "run", realtime)
    dynamic_service(user, DYNAMIC_INPUT, voice_audio.BEIJING, (OUTPUT, voice_hub.REALTIME))
    verify(user, DYNAMIC_INPUT, OUTPUT, voice_hub.REALTIME)
    choose(user, (OUTPUT, DYNAMIC_INPUT, voice_hub.REALTIME))
    output = call(user, OUT)
    assert output["target"] == voice_audio.BEIJING
    send(user, preview(user, output))
    assert log == ["speak", "speak"]


def test_manual_compatibility_is_not_an_automatic_catalog_guess():
    for task in (INPUT, OUTPUT):
        assert voice_hub.supports(DYNAMIC_OUTPUT, "generic-user-selected", task, manual=True)
        assert not voice_hub.supports(DYNAMIC_OUTPUT, "generic-user-selected", task)
        assert not voice_hub.supports("unregistered", "api-model", task, manual=True)
        assert not voice_hub.supports(DYNAMIC_INPUT, "", task, manual=True)
        assert voice_hub.supports(DYNAMIC_INPUT, voice_hub.REALTIME, task, base_url=voice_audio.BEIJING)
        assert not voice_hub.supports(DYNAMIC_INPUT, voice_hub.REALTIME, task, base_url=MOCK_URL)


@pytest.mark.parametrize(
    "address,code,rejected",
    [
        ("https://ark.cn-beijing.volces.com/api/v3", "ModelNotOpen", True),
        ("https://ark.cn-beijing.volces.com/api/v3", "other", False),
        (MOCK_URL, "ModelNotOpen", False),
    ],
)
def test_only_explicit_model_denial_from_exact_official_origin_is_per_model(
    user, monkeypatch, address, code, rejected
):
    begin(user)
    calls = []

    def deny_model(req):
        calls.append(req.url.path)
        return httpx.Response(404, json={"error": {"code": code, "message": "not for the client"}})

    with_transport(monkeypatch, deny_model)
    dynamic_service(user, DYNAMIC_OUTPUT, address, (INPUT, "fixture-asr"), (OUTPUT, "fixture-tts"))
    result = verify(user, DYNAMIC_OUTPUT, OUTPUT, "fixture-tts", 200 if rejected else 422)
    assert "not for the client" not in str(result) and len(calls) == 1
    rows = next(r for r in call(user, HUB)["services"] if r["id"] == DYNAMIC_OUTPUT)["models"]
    assert {r["id"]: r["denied"] for r in rows} == {
        "fixture-asr": [],
        "fixture-tts": [OUTPUT] if rejected else [],
    }
    assert not any(r["verified"] for r in rows)
    choose(user, (OUTPUT, DYNAMIC_OUTPUT, "fixture-tts"), status=409)


def test_old_service_id_does_not_override_a_new_standard_address(user, monkeypatch):
    begin(user)
    calls = []

    def respond(req):
        assert req.url.path == "/v1/audio/speech"
        assert req.headers["host"] == urlsplit(MOCK_URL).hostname
        assert req.headers["authorization"] == "Bearer service-key-lian"
        assert json.loads(req.content)["model"] == voice_hub.REALTIME
        calls.append(req.url.path)
        return httpx.Response(200, headers={"Content-Type": "audio/pcm"}, content=SYNTHETIC)

    with_transport(monkeypatch, respond)
    dynamic_service(user, "bailian", MOCK_URL, (OUTPUT, voice_hub.REALTIME))
    verify(user, "bailian", OUTPUT, voice_hub.REALTIME)
    choose(user, (OUTPUT, "bailian", voice_hub.REALTIME))
    route = call(user, OUT)
    assert route["target"] == MOCK_URL and not route["legacy"]
    send(user, preview(user, route))
    assert len(calls) == 2
    assert not voice_hub.supports("bailian", voice_hub.REALTIME, OUTPUT, base_url=MOCK_URL)
    assert not voice_hub.supports("bailian", voice_hub.REALTIME, OUTPUT)
