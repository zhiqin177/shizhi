"""Offline service integration. All provider boundaries are replaced before confirmation."""

import json
import time
from threading import Event

import pytest
from conftest import sign_in
from library_support import call

from app.tools.providers import Reply

BASE = "settings/skills/model/"
DRAFT = dict(
    name="比较工具响应",
    description="逐项对齐原文",
    question="改版的可用范围是什么？",
    constraints="仅用公开发布资料",
    report_format="注明版本和可回查出处",
)
BRIEF = "按版本对比公开发布记录，保留原始出处"


def model(user, provider="chatgpt", task="text"):
    options = call(user, "settings/models")["items"]
    row = next(r for r in options if r["task"] == task)
    return call(
        user, "settings/models/" + task, "PUT", choice=provider, version=row["version"], confirm=True
    )


def enable(user, enabled=True):
    row = next(r for r in call(user, "skills") if r["skill"] == "open-technology")
    current = call(
        user, "skills/open-technology", "PUT", enabled=enabled, confirm=True, version=row["version"]
    )
    return dict(skill=current["skill"], skill_version=current["version"], brief=BRIEF)


def prepare(user):
    data = enable(user)
    pref = model(user)
    pre = call(user, BASE + "preview", "POST", **data)
    assert pre["provider"] == "chatgpt" and pre["model"] == "sample-model"
    assert pre["preference_version"] == pref["version"]
    assert pre["brief"] == BRIEF and not pre["metered"]
    assert user.accounts.calls == 0 and not user.calls
    return dict(**data, id=pre["id"])


def confirm(user, data, status=202, **extra):
    return call(
        user,
        BASE + "confirm",
        "POST",
        status,
        **(dict(**data, confirm=True, public_only=True, accept_metered=False) | extra),
    )


def settle(user, data):
    for _ in range(320):
        resp = call(user, BASE + "result", "POST", **data)
        if resp["status"] != "pending":
            return resp
        time.sleep(0.01)
    pytest.fail("fake provider did not finish")


def stub(user, result, *, started=None, release=None):
    def fake(job, cfg, usage):
        user.calls.append(job)
        if started is not None:
            started.set()
            assert release.wait(3)
        if isinstance(result, Exception):
            raise result
        return Reply(
            result if isinstance(result, str) else json.dumps(result, ensure_ascii=False), usage
        )

    user.state.agent.generate = fake


def test_selected_provider_requires_exact_preview_then_one_confirmation(user):
    data = prepare(user)
    stub(user, DRAFT)
    for extra in (
        {"confirm": 1},
        {"public_only": False},
        {"accept_metered": 1},
        {"provider": "api"},
        {"skill": "invented", "model": "forged"},
    ):
        confirm(user, data, 422, **extra)
    confirm(user, data, 409, brief="不同的请求")
    assert not user.calls
    assert confirm(user, data)["status"] == "pending"
    confirm(user, data, 409)
    reply = settle(user, data)
    assert reply["status"] == "done" and reply["proposal"]["draft"] == dict(
        skill=data["skill"], **DRAFT
    )
    assert not reply["proposal"]["saved"] and not reply["proposal"]["sent"]
    assert len(user.calls) == 1
    sent = user.calls[0]
    assert sent.provider == "chatgpt" and sent.model == "sample-model"
    assert [m.text for m in sent.materials] == ["GitHub 开源与新技术", BRIEF]
    assert call(user, "settings/skills")["items"] == []
    call(user, BASE + "result", "POST", 409, **data)


@pytest.mark.parametrize("cause", ["disable", "repick", "logout", "other_session", "change_account"])
def test_preview_cannot_cross_session_skill_or_provider(user, cause):
    data = prepare(user)
    if cause == "disable":
        enable(user, False)
    if cause == "repick":
        model(user, "local")
    if cause == "logout":
        call(user, "session", "DELETE")
    if cause == "other_session":
        sign_in(user.client)
    if cause == "change_account":
        user.accounts.current.chatgpt.model = "changed-model"
    confirm(user, data, 401 if cause == "logout" else 409)
    assert not user.calls


def test_closed_by_default_and_sensitive_or_inactive_cannot_dispatch(user):
    data = enable(user)
    call(user, BASE + "preview", "POST", 409, **data)
    model(user, "local")
    call(user, BASE + "preview", "POST", 409, **data)
    model(user, "deepseek")
    call(user, BASE + "preview", "POST", 403, **data)
    model(user, "chatgpt")
    for sensitive in (
        "测试 https://example.org",
        "user@example.org",
        "文件 /Users/fictional/notes",
        user.state.config.read().invite,
    ):
        call(user, BASE + "preview", "POST", 422, **(data | {"brief": sensitive}))
    enable(user, False)
    call(user, BASE + "preview", "POST", 409, **data)
    assert not user.calls and not user.accounts.calls


@pytest.mark.parametrize(
    "bad",
    [
        TimeoutError(),
        RuntimeError("provider detail"),
        {"unexpected": 1},
        DRAFT | {"command": "run"},
        DRAFT | {"question": "https://example.org/private"},
    ],
)
def test_bad_model_body_is_not_a_draft_and_no_resend(user, bad):
    data = prepare(user)
    stub(user, bad)
    confirm(user, data)
    result = settle(user, data)
    assert result["status"] == "failed" and result["proposal"] is None
    assert not any(x in str(result) for x in ("provider detail", "https://", "command"))
    confirm(user, data, 409)
    assert len(user.calls) == 1 and not call(user, "settings/skills")["items"]


@pytest.mark.parametrize("event", ["cancel", "change", "disable"])
def test_late_provider_reply_does_not_bypass_withdrawal(user, event):
    data = prepare(user)
    started, release = Event(), Event()
    stub(user, DRAFT, started=started, release=release)
    try:
        confirm(user, data)
        assert started.wait(2)
        if event == "cancel":
            call(user, BASE + "cancel", "POST", id=data["id"], confirm=True)
        elif event == "change":
            model(user, "local")
        else:
            enable(user, False)
    finally:
        release.set()
    if event == "cancel":
        assert settle(user, data)["status"] == "cancelled"
    else:
        call(user, BASE + "result", "POST", 409, **data)
    assert len(user.calls) == 1 and not call(user, "settings/skills")["items"]
