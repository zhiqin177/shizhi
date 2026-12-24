import asyncio
import json
import socket
from contextlib import contextmanager
from types import SimpleNamespace

import httpx
import pytest
from conftest import preview, save

from app.schemas.contracts import JobView, Usage
from app.tools import providers


@pytest.fixture
def api_inputs(user):
    save(user)
    return JobView.model_validate(preview(user, "api")), user.state.config.read(), Usage()


def install_http(monkeypatch, handler):
    async def resolve(base):
        assert base == "https://api.example.com/v1"
        return "https://8.8.8.8/v1/chat/completions", "api.example.com", "api.example.com"

    monkeypatch.setattr(providers, "api_address", resolve)
    default = httpx.AsyncClient

    def client(**kwargs):
        assert not kwargs["trust_env"] and not kwargs["follow_redirects"]
        return default(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(providers.httpx, "AsyncClient", client)


def test_compatible_only_sends_permitted_request(api_inputs, monkeypatch):
    job, cfg, stats = api_inputs
    calls = []

    def handler(request):
        calls.append(request.url)
        assert request.method == "POST" and str(request.url) == "https://8.8.8.8/v1/chat/completions"
        assert (
            request.headers["Host"] == "api.example.com"
            and request.extensions["sni_hostname"] == "api.example.com"
        )
        assert request.headers["Authorization"] == "Bearer " + cfg.api_key
        assert (
            cfg.api_key.encode() not in request.content and cfg.invite.encode() not in request.content
        )
        assert json.loads(request.content) == {
            "messages": providers.messages(job),
            "model": job.model,
            "max_tokens": cfg.max_tokens,
            "stream": False,
        }
        return httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "stop", "message": {"content": "unit-result"}}],
                "usage": {"prompt_tokens": 16, "completion_tokens": 22},
                "id": "sample-request",
            },
        )

    install_http(monkeypatch, handler)
    result = providers.generate(job, cfg, stats)
    assert result.text == "unit-result" and result.usage.request_id == "sample-request"
    assert stats.input_tokens == 16 and stats.output_tokens == 22 and len(calls) == 1


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (401, "auth"),
        (403, "auth"),
        (402, "limit"),
        (429, "limit"),
        (500, "upstream"),
        (302, "upstream"),
    ],
)
def test_never_redirect_or_retry_http_response(api_inputs, monkeypatch, status, code):
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(
            status, headers={"Location": "https://other.invalid"}, text="private-marker"
        )

    install_http(monkeypatch, handler)
    with pytest.raises(providers.ProviderError, match=code):
        providers.generate(*api_inputs)
    assert len(calls) == 1 and api_inputs[2].retries == 0


@pytest.mark.parametrize(
    ("kind", "count"),
    [
        (httpx.ConnectError, 2),
        (httpx.ConnectTimeout, 2),
        (httpx.ReadTimeout, 1),
        (httpx.WriteTimeout, 1),
        (httpx.RemoteProtocolError, 1),
    ],
)
def test_retry_only_if_connection_not_established(api_inputs, monkeypatch, kind, count):
    calls = []

    def handler(request):
        calls.append(1)
        raise kind("unavailable")

    install_http(monkeypatch, handler)
    with pytest.raises((providers.ProviderError, httpx.HTTPError)):
        providers.generate(*api_inputs)
    assert len(calls) == count and api_inputs[2].retries == count - 1


@pytest.mark.parametrize(
    "body",
    [
        {"choices": [{"message": {"content": "", "tool_calls": [{}]}}]},
        {"choices": [{"message": {"content": "", "function_call": {"name": "run"}}}]},
        {"choices": [{"message": {"content": ""}, "finish_reason": "length"}]},
        {"choices": [{"message": {"content": "a" * 280000}}]},
    ],
)
def test_reject_tool_call_partial_result_or_oversize_body(api_inputs, monkeypatch, body):
    install_http(monkeypatch, lambda request: httpx.Response(200, json=body))
    with pytest.raises(providers.ProviderError):
        providers.generate(*api_inputs)


@pytest.mark.parametrize("records", [[], ["127.0.0.1"], ["8.8.8.8", "10.0.0.1"], ["::1", "8.8.8.8"]])
def test_block_mixed_dns_results(monkeypatch, records):
    monkeypatch.setattr(
        socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", (ip, 443)) for ip in records]
    )
    with pytest.raises(providers.ProviderError, match="unsafe_address"):
        asyncio.run(providers.api_address("https://api.example.com/v1"))


def test_valid_dns_pinned_with_custom_port(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", ("8.8.8.8", 8443))])
    assert asyncio.run(providers.api_address("https://api.example.com:8443/v1")) == (
        "https://8.8.8.8:8443/v1/chat/completions",
        "api.example.com:8443",
        "api.example.com",
    )


def test_chatgpt_client_arguments_and_response(user, monkeypatch):
    job = JobView.model_validate(preview(user))
    cfg = user.state.config.read()
    frames = iter(
        [
            b'{"type":"turn.started"}',
            b'{"type":"item.completed","item":{"type":"agent_message","text":"result"}}',
            b'{"type":"turn.completed","usage":{"input_tokens":27,"output_tokens":12}}',
            None,
        ]
    )
    sent = []

    @contextmanager
    def fake_client(args, timeout, cwd):
        assert args[1] == "exec" and args[-1] == "-" and timeout > 0
        for value in [
            "--ephemeral",
            "--ignore-user-config",
            "--no-subagents",
            "--output-schema",
            "read-only",
            "shell_tool",
            "apps",
            "plugins",
            "hooks",
            "memories",
            'forced_login_method="chatgpt"',
            "model_providers.shizhi_chatgpt.request_max_retries=0",
            "model_providers.shizhi_chatgpt.stream_max_retries=0",
            "skills.include_instructions=false",
        ]:
            assert value in args
        assert not any("base_url=" in value for value in args)
        assert cfg.invite not in str(args)
        yield SimpleNamespace(
            send=sent.append,
            process=SimpleNamespace(stdin=SimpleNamespace(close=lambda: None), wait=lambda timeout: 0),
            line=lambda: next(frames),
        )

    monkeypatch.setattr(providers, "client", fake_client)
    monkeypatch.setattr(providers, "executable", lambda name: "codex")
    monkeypatch.setattr(providers, "probe", lambda name: user.accounts.current.chatgpt)
    reply = providers.generate(job, cfg, Usage())
    assert reply.text == "result" and reply.usage.input_tokens == 27 and reply.usage.output_tokens == 12
    assert len(sent) == 1 and sent[0].endswith(providers.messages(job)[1]["content"])


@pytest.mark.parametrize(
    ("change", "expected"), [("unknown", "unverified"), ("exhausted", "limit"), ("model", "changed")]
)
def test_chatgpt_rechecks_before_sending(user, monkeypatch, change, expected):
    job = JobView.model_validate(preview(user))
    account = user.accounts.current.chatgpt
    if change == "model":
        account.model = "new-model"
    else:
        account.state = change
    monkeypatch.setattr(providers, "executable", lambda name: "codex")
    monkeypatch.setattr(providers, "probe", lambda name: account)
    monkeypatch.setattr(providers, "client", lambda *args: pytest.fail("must not start inference"))
    with pytest.raises(providers.ProviderError, match=expected):
        providers.chatgpt(job, user.state.config.read(), Usage())


def test_deepseek_sdk_roundtrip_and_known_usage(user, monkeypatch):
    user.state.config._replace({"SHIZHI_ALLOW_METERED": "true"})
    job = JobView.model_validate(preview(user, "deepseek"))
    cfg = user.state.config.read()

    def harness(exe, version, timeout, request):
        assert request["model"] == job.model and request["max_tokens"] == cfg.max_tokens
        assert request["prompt"].endswith(providers.messages(job)[1]["content"])
        assert "api_key" not in request and cfg.invite not in request["prompt"]
        return {
            "status": "complete",
            "text": "result",
            "input": 14,
            "output": 6,
            "request_id": "req1",
            "first_ms": 82,
        }

    monkeypatch.setattr(providers, "executable", lambda name: "dsh")
    monkeypatch.setattr(providers, "probe", lambda name: user.accounts.current.deepseek)
    monkeypatch.setattr(providers, "harness_request", harness)
    reply = providers.generate(job, cfg, Usage())
    assert reply.text == "result" and reply.usage.first_ms == 82 and reply.usage.request_id == "req1"
