"""Fictional desktop connection checks and mixed model changes. No audio hardware or network."""

import json
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from conftest import ORIGIN, PREFIX, FakeAccounts, open_client, save, sign_in
from library_support import call
from test_metered_controls import change
from test_model_choices import items, pick
from test_providers import install_http
from test_voice_input import PATH, prefer
from test_voice_permissions import encoded, wave

from app.core.errors import AppError
from app.main import create_app
from app.schemas.contracts import SetMetered
from app.services import model_choices, voice, voice_input
from app.tools import providers, qwen_voice, voice_sample

_transcribe = providers.transcribe_audio
CHECK = "settings/api/check"
QWEN = "settings/voice/qwen"


def deny(*args, **kwargs):
    pytest.fail("unexpected provider, microphone, platform or model call")


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.setattr(model_choices, "ocr_available", lambda: False)
    monkeypatch.setattr(model_choices, "vector_available", lambda state: None)
    monkeypatch.setattr(voice_sample, "sample", lambda: encoded(wave(8000)))
    monkeypatch.setattr(qwen_voice, "run", deny)
    monkeypatch.setattr(providers, "api_address", deny)
    monkeypatch.setattr(providers, "transcribe_audio", deny)


def trial(user, kind="models", **extra):
    user.client.headers["origin"] = ORIGIN
    rev = call(user, "settings")["revision"]
    setup = dict(base_url="https://api.example.com/v1", model="sample-test", api_key="fictional-probe")
    if kind == "qwen":
        setup = dict(key="qwen-test-sample", confirm=True)
    return dict(
        confirm=True,
        request_id=uuid4().hex,
        kind=kind,
        accept_metered=kind != "models",
        setup=dict(revision=rev, enabled=True, **setup) | extra,
    )


def test_list_deduplicates_and_filters_without_enabling_disclosing_or_persisting(
    user, monkeypatch, caplog
):
    previous = save(user).json()
    data = trial(user)
    calls = []

    def response(req):
        calls.append(req.method)
        assert req.method == "GET" and req.url.path == "/v1/models" and not req.url.query
        assert req.headers["host"] == req.extensions["sni_hostname"] == "api.example.com"
        assert req.headers["authorization"] == "Bearer fictional-probe"
        assert req.content == b""
        return httpx.Response(
            200,
            json={
                "data": [
                    {"id": i, "owner": "not-a-model"}
                    for i in [
                        "a/b:1",
                        "a/b:1",
                        "fictional-probe",
                        "sample-value",
                        "x\ny",
                        None,
                        "not a name",
                        "y-2",
                    ]
                ]
            },
        )

    install_http(monkeypatch, response)
    result = call(user, CHECK, "POST", **data)
    assert result["models"] == ["a/b:1", "y-2"] and result["revision"] == previous["revision"]
    assert call(user, CHECK, "POST", 409, **data)["error"]["code"] == "stale_preview"
    assert call(user, "settings") == previous and calls == ["GET"]
    assert "fictional-probe" not in caplog.text + user.state.config.paths.env.read_text() + str(result)
    assert not call(user, "settings/voice")["enabled"]


@pytest.mark.parametrize(
    "status,body,code",
    [
        (401, {}, "probe_auth"),
        (403, {}, "probe_auth"),
        (429, {}, "probe_limit"),
        (404, {}, "probe_directory"),
        (301, {}, "probe_unavailable"),
        (200, {"data": [{"id": "fictional-probe"}]}, "probe_directory"),
        (200, {"data": [], "error": "do not echo"}, "probe_directory"),
    ],
)
def test_directory_error_never_revokes_desktop_or_echoes_upstream(
    user, monkeypatch, status, body, code
):
    install_http(monkeypatch, lambda req: httpx.Response(status, json=body))
    result = call(user, CHECK, "POST", 422, **trial(user))
    assert result["error"]["code"] == code and "fictional-probe" not in str(result)
    assert not call(user, "settings")["enabled"]


def test_probes_require_origin_exact_grant_and_same_address(user):
    assert save(user).status_code == 200
    draft = trial(user, "text")
    for key, value in [("origin", "https://elsewhere.invalid"), ("sec-fetch-site", "cross-site")]:
        assert user.client.post(PREFIX + CHECK, json=draft, headers={key: value}).status_code == 403
    call(user, CHECK, "POST", 403, **draft)
    call(user, CHECK, "POST", 422, **(draft | {"confirm": 1}))
    call(user, CHECK, "POST", 422, **trial(user, base_url="http://127.0.0.1"))
    call(user, CHECK, "POST", 422, **trial(user, api_key=None, base_url="https://api.example.com/v2"))
    change(user, call(user, "settings"), True)
    call(user, CHECK, "POST", 409, **draft)
    call(user, CHECK, "POST", 403, **(trial(user, "text") | {"accept_metered": False}))
    call(user, CHECK, "POST", 422, **trial(user, "qwen", key="sample-value"))
    call(user, CHECK, "POST", 422, **trial(user, "qwen", clear=True))
    call(user, CHECK, "POST", 422, **(trial(user, "qwen") | {"kind": "text"}))
    call(user, CHECK, "POST", 422, **(trial(user) | {"prompt": "not a chat endpoint"}))
    assert not user.calls


@pytest.mark.parametrize("mode", ["success", "wrong", "truncated", "tool", "revoked"])
def test_model_challenge_requires_actual_complete_answer_and_current_authority(user, monkeypatch, mode):
    change(user, call(user, "settings"), True)
    assert save(user).status_code == 200
    data = trial(user, "text", api_key=None)
    calls = []

    def response(req):
        calls.append(req.method)
        assert req.headers["authorization"] == "Bearer sample-value"
        assert req.url.path == "/v1/chat/completions" and req.method == "POST"
        body = json.loads(req.content)
        assert body["model"] == "sample-test" and len(body["messages"]) == 1 and not body["stream"]
        answer = body["messages"][0]["content"].split("：")[-1]
        assert answer.startswith("SZ") and len(answer) == 12
        message = {"content": answer if mode != "wrong" else "wrong"}
        if mode == "tool":
            message["tool_calls"] = [{"function": "forbidden"}]
        if mode == "revoked":
            user.state.config.set_metered(
                SetMetered(revision=data["setup"]["revision"], enabled=False, confirm=True)
            )
        return httpx.Response(
            200,
            json={
                "choices": [
                    {"message": message, "finish_reason": "length" if mode == "truncated" else "stop"}
                ]
            },
        )

    install_http(monkeypatch, response)
    result = call(user, CHECK, "POST", {"success": 200, "revoked": 409}.get(mode, 422), **data)
    assert calls == ["POST"] and "sample-value" not in str(result)
    assert call(user, "settings")["model"] == "unit-test"
    if mode == "success":
        assert result["kind"] == "text" and not result["models"]
    else:
        assert "error" in result


def test_separate_qwen_sample_is_not_an_implicit_save_or_microphone_grant(user, monkeypatch):
    change(user, call(user, "settings"), True)
    before = call(user, QWEN)

    def recognize(kind, key, audio, check):
        check()
        assert kind == "transcribe" and key == "qwen-test-sample" and audio
        return {"text": voice_sample.PHRASE}

    monkeypatch.setattr(qwen_voice, "run", recognize)
    assert call(user, CHECK, "POST", **trial(user, "qwen"))["kind"] == "qwen"
    assert call(user, QWEN) == before and not call(user, "settings/voice")["enabled"]
    monkeypatch.setattr(qwen_voice, "run", lambda *args: {"text": "无效转写"})
    assert call(user, CHECK, "POST", 422, **trial(user, "qwen"))["error"]["code"] == "voice_test_failed"


def selection(user, engine="local", model="", **options):
    data = prefer(call(user, PATH), engine, model)
    rows = items(user)
    data["choices"] = dict(
        confirm=True,
        revision=data["config_revision"],
        items=[dict(task=k, version=rows[k]["version"], choice=v) for k, v in options.items()],
    )
    return data


def test_mixed_form_commits_all_five_reopens_and_does_not_cross_invalidate(paths, monkeypatch):
    app = create_app(paths, accounts=FakeAccounts())
    with open_client(app) as client:
        sign_in(client)
        client.headers["origin"] = ORIGIN
        user = SimpleNamespace(client=client, state=app.state)
        change(user, call(user, "settings"), True)
        assert save(user).status_code == 200
        call(user, QWEN, "PUT", **trial(user, "qwen")["setup"])
        monkeypatch.setattr(qwen_voice, "run", lambda *args: {"text": voice_sample.PHRASE})
        form = selection(
            user,
            "qwen",
            voice_input.QWEN,
            text="api",
            vision="local",
            retrieval="local",
            rerank="local",
        )
        selected = call(user, PATH, "PUT", **form)
        assert selected["verified"] and selected["effective"] == "qwen"
        assert all(i["selected"] == ("api" if t == "text" else "local") for t, i in items(user).items())
        call(user, PATH, "PUT", 409, **form)
        assert not call(user, "settings/voice")["enabled"]
    app = create_app(paths, accounts=FakeAccounts())
    with open_client(app) as client:
        sign_in(client)
        client.headers["origin"] = ORIGIN
        user = SimpleNamespace(client=client, state=app.state)
        assert call(user, PATH) == selected and not items(user)["text"]["needs_confirmation"]
        assert save(user, model="another-text").status_code == 200
        assert call(user, PATH)["effective"] == "qwen" and items(user)["text"]["needs_confirmation"]
        pick(user, "text", "api", items(user)["text"]["version"])
        call(user, QWEN, "PUT", **trial(user, "qwen", enabled=False, key="")["setup"])
        assert (
            call(user, PATH)["effective"] == "local" and not items(user)["text"]["needs_confirmation"]
        )
        change(user, call(user, "settings"), False)
        change(user, call(user, "settings"), True)
        assert items(user)["text"]["needs_confirmation"]
        again = call(user, PATH, "PUT", **prefer(call(user, PATH), "local", ""))
        assert call(user, PATH) == again and again["revision"] != selected["revision"]


def test_mixed_conflict_or_failed_stage_never_partially_commits(user, monkeypatch):
    user.client.headers["origin"] = ORIGIN
    call(user, PATH, "PUT", **selection(user, text="local"))
    before = call(user, PATH)
    stale = selection(user, text="off", vision="local")
    pick(user, "vision", "local")
    original = items(user)
    call(user, PATH, "PUT", 409, **stale)
    assert call(user, PATH) == before and items(user) == original
    fresh = selection(user, text="off")
    save_file = voice.save_private

    def fail_after_stage(*args):
        save_file(*args)
        raise AppError("voice_invalid", "模拟写入失败", 503)

    monkeypatch.setattr(voice, "save_private", fail_after_stage)
    call(user, PATH, "PUT", 503, **fresh)
    assert call(user, PATH) == before and items(user) == original


def test_stale_last_task_rejected_before_voice_test(user):
    user.client.headers["origin"] = ORIGIN
    change(user, call(user, "settings"), True)
    assert save(user).status_code == 200
    data = selection(user, "api", "fixture-audio", vision="local", text="api")
    pick(user, "text", "local")
    call(user, PATH, "PUT", 409, **data)
    assert call(user, PATH)["preferred"] == "local" and items(user)["vision"]["selected"] == "off"


@pytest.mark.parametrize(
    ("base", "name", "direct"),
    [
        ("https://aihubmix.com/v1", "xiaomi-mimo-v2.6-flash-free", True),
        ("https://aihubmix.com/v1", "unrelated", False),
        ("https://api.example.com/v1", "xiaomi-mimo-v2.6-flash-free", False),
    ],
)
def test_one_provider_transcription_direct_mode_and_no_hidden_response(
    user, monkeypatch, base, name, direct
):
    import asyncio

    from app.schemas.contracts import Usage

    assert save(user, base_url=base).status_code == 200
    cfg = user.state.config.read()
    seen = []

    async def capture(body, cfg, stats, *, attempts, composer):
        assert attempts == 1 and composer
        seen.append(body)
        return providers.Reply(voice_sample.PHRASE, stats)

    monkeypatch.setattr(providers, "_completion", capture)
    result = asyncio.run(_transcribe(name, encoded(wave(8000)), cfg, Usage()))
    assert result.text == voice_sample.PHRASE and len(seen) == 1
    assert seen[0].get("thinking") == ({"type": "disabled"} if direct else None)
    assert seen[0]["model"] == name and seen[0]["messages"][0]["content"][0]["type"] == "input_audio"


def test_empty_visible_asr_is_not_a_transcript_or_retried(user, monkeypatch):
    user.client.headers["origin"] = ORIGIN
    change(user, call(user, "settings"), True)
    assert save(user).status_code == 200
    seen = []

    def response(req):
        seen.append(req.method)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {"content": "", "reasoning_content": voice_sample.PHRASE},
                        "finish_reason": "stop",
                    }
                ]
            },
        )

    install_http(monkeypatch, response)
    monkeypatch.setattr(providers, "transcribe_audio", _transcribe)
    original = call(user, PATH)
    assert (
        call(user, PATH, "PUT", 503, **prefer(original))["error"]["code"] == "voice_model_unavailable"
    )
    assert seen == ["POST"] and call(user, PATH) == original
