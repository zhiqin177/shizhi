"""Preferences are local display state, never provider permissions."""

import pytest
from library_support import call
from test_research_replay import offline

from app.models.model_choices import ModelChoice
from app.repositories.owned import writing
from app.services import model_choices


@pytest.fixture(autouse=True)
def no_platform_check(monkeypatch):
    monkeypatch.setattr(model_choices, "ocr_available", lambda: False)


BASE = "settings/models"


def items(t):
    data = call(t, BASE)
    assert data["advisory_only"]
    return {i["task"]: i for i in data["items"]}


def pick(t, route, key, v=1, status=200, **kw):
    return call(
        t, BASE + "/" + route, "PUT", status, **(dict(confirm=True, choice=key, version=v) | kw)
    )


def test_persisting_independent_preferences_never_authorizes_dispatch(paths):
    with offline(paths) as t:
        before = call(t, "settings")
        assert set(items(t)) == {"text", "vision", "retrieval", "rerank"}
        assert all(i["selected"] == "off" for i in items(t).values())
        p = pick(t, "text", "chatgpt")
        pick(t, "text", "deepseek", status=409)
        assert pick(t, "retrieval", "local")["selected"] == "local"
        assert call(t, "settings") == before
    with offline(paths) as t:
        assert items(t)["text"] == p
        assert pick(t, "text", "off", p["version"])["selected"] == "off"
        assert items(t)["retrieval"]["selected"] == "local"
        assert call(t, "settings") == before


@pytest.mark.parametrize(
    "task,key",
    [
        ("vision", "api"),
        ("vision", "chatgpt"),
        ("vision", "deepseek"),
        ("vision", "ocr"),
        ("retrieval", "embedding"),
        ("retrieval", "deepseek"),
        ("text", "api"),
        ("rerank", "deepseek"),
        ("rerank", "chatgpt"),
    ],
)
def test_unconnected_choices_cannot_be_selected(user, task, key):
    before = items(user)
    pick(user, task, key, status=409)
    assert items(user) == before
    assert not user.calls and not user.accounts.calls


@pytest.mark.parametrize(
    "fields",
    [
        dict(confirm=1),
        dict(confirm=False),
        dict(provider="deepseek"),
        dict(model="abc"),
        dict(enabled=True),
        dict(task="text"),
        dict(choice="voice"),
    ],
)
def test_cannot_sneak_in_provider_options(user, fields):
    pick(user, "text", "local", status=422, **fields)
    assert items(user)["text"]["selected"] == "off"


def test_local_settings_change_requires_new_preference_acknowledgement(user):
    source = call(user, "settings")
    api = call(
        user,
        "settings/api",
        "PUT",
        base_url="https://example.test/v1",
        model="test-text",
        enabled=True,
        api_key="sample",
        revision=source["revision"],
    )
    pref = pick(user, "text", "api")
    assert "example.test" not in str(pref) and "sample" not in str(pref)
    assert not pref["needs_confirmation"]
    call(user, "settings/api", "DELETE", confirm=True, revision=api["revision"])
    stale = items(user)["text"]
    assert stale["needs_confirmation"]
    assert not next(r for r in stale["options"] if r["key"] == "api")["selectable"]
    assert not user.calls and not user.accounts.calls


def test_no_implicit_authorization_or_crossover(user):
    with writing(user.state.db) as db:
        db.add(
            ModelChoice(owner_id="other", task="text", version=9, choice="chatgpt", binding="x" * 64)
        )
    text = items(user)["text"]
    assert text["selected"] == "off" and text["version"] == 1
    old = call(user, "settings")
    pick(user, "text", "deepseek")
    assert call(user, "settings") == old
    assert user.state.ask_selector is None and not user.state.ask_allowlist
    assert user.state.topic_selector is None and not user.state.topic_allowlist
    assert not user.calls and not user.accounts.calls


def test_anonymous_cannot_inspect_or_edit(context):
    call(context, BASE, status=401)
    pick(context, "text", "local", status=401)


def test_system_ocr_only_when_available(user, monkeypatch):
    monkeypatch.setattr(model_choices, "ocr_available", lambda: True)
    assert items(user)["vision"]["recommended"] == "ocr"
    pref = pick(user, "vision", "ocr")
    assert pref["selected"] == "ocr" and not pref["needs_confirmation"]
    for key in ["api", "chatgpt", "deepseek"]:
        pick(user, "vision", key, pref["version"], 409)
    monkeypatch.setattr(model_choices, "ocr_available", lambda: False)
    stale = items(user)["vision"]
    assert stale["needs_confirmation"] and stale["recommended"] == "local"
    pick(user, "vision", "ocr", pref["version"], 409)
    assert not user.accounts.calls and not user.calls
