"""Only inspect the preflight rules and parser. Never launch a model or write smoke evidence."""

import importlib.util
import json
from collections import Counter
from html.parser import HTMLParser
from types import SimpleNamespace

import pytest
from conftest import preview

from app.core.config import BACKEND
from app.schemas.contracts import JobView, Provider, Usage
from app.tools.providers import ProviderError, read_codex


def script(name):
    file = BACKEND.parent / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location("shizhi_" + name, file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_exactly_five_preapproved_samples_and_one_authorization(user):
    smoke = script("smoke")
    job = JobView.model_validate(preview(user, categories=["public", "research", "project"]))
    cfg = user.state.config.read()
    smoke.validate_preview(job, Provider.CHATGPT, cfg)
    smoke.reserve(user.paths.data, "offline-one", job)
    with pytest.raises(SystemExit, match="拒绝重发"):
        smoke.reserve(user.paths.data, "offline-one", job)
    with pytest.raises(SystemExit):
        smoke.validate_preview(job, Provider.API, cfg)
    job.materials[1].text = cfg.invite
    with pytest.raises(SystemExit):
        smoke.validate_preview(job, Provider.CHATGPT, cfg)
    job.materials.pop()
    with pytest.raises(SystemExit):
        smoke.validate_preview(job, Provider.CHATGPT, cfg)


@pytest.mark.parametrize("provider", list(Provider))
def test_no_real_smoke_on_an_isolated_instance(paths, provider):
    smoke = script("smoke")
    with pytest.raises(SystemExit, match="临时实例"):
        smoke.run(provider, "offline-two", False)
    assert not paths.env.exists()


@pytest.mark.parametrize("provider,accept", [("chatgpt", True), ("deepseek", False), ("api", False)])
def test_mismatched_billing_flags_stop_before_config(monkeypatch, provider, accept):
    smoke = script("smoke")
    monkeypatch.delenv("SHIZHI_INSTANCE_DIR", raising=False)
    monkeypatch.setattr(smoke, "Config", lambda *args: pytest.fail("unexpected config read"))
    with pytest.raises(SystemExit, match="按量"):
        smoke.run(Provider(provider), "offline-three", accept)


@pytest.mark.parametrize(
    "event,expected",
    [
        ({"type": "item.started", "item": {"type": "command_execution"}}, "forbidden_action"),
        ({"type": "item.completed", "item": {"type": "error", "severity": "error"}}, "upstream"),
        ({"type": "turn.failed"}, "upstream"),
        ({"type": "turn.completed"}, "upstream"),
    ],
)
def test_cli_aborts_on_tools_and_fatal_errors(event, expected):
    queue = iter([json.dumps(event)])
    pipe = SimpleNamespace(
        line=lambda: next(queue, None), process=SimpleNamespace(wait=lambda timeout: 0)
    )
    with pytest.raises(ProviderError, match=expected):
        read_codex(pipe, Usage())


def test_cli_warnings_are_not_retained_as_sensitive_content():
    frames = [
        {
            "type": "item.completed",
            "item": {"type": "error", "severity": "warning", "message": "private-marker"},
        },
        {"type": "turn.started"},
        {"type": "item.completed", "item": {"type": "agent_message", "text": "result"}},
        {"type": "turn.completed", "usage": {"input_tokens": 17, "output_tokens": 12}},
    ]
    queue = iter(map(json.dumps, frames))
    pipe = SimpleNamespace(
        line=lambda: next(queue, None), process=SimpleNamespace(wait=lambda timeout: 0)
    )
    reply = read_codex(pipe, Usage())
    assert reply.text == "result" and reply.usage.warnings == 1
    assert reply.usage.attempted and "private-marker" not in str(reply)


def test_preview_html_uses_unique_ids_and_local_assets_only():
    ids = []

    class Page(HTMLParser):
        def handle_starttag(self, tag, attrs):
            for name, value in attrs:
                if name == "id":
                    ids.append(value)
                if name in ("href", "src"):
                    assert value.startswith(("#", "/assets/"))

    Page().feed((BACKEND / "static/index.html").read_text())
    assert max(Counter(ids).values()) == 1 and "history" in ids
