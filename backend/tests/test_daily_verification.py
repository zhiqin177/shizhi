"""The integration test uses the same review batch with a fake provider, never a real call."""

import importlib

import pytest
from conftest import confirm, wait_result
from library_support import call

from app.core.config import BACKEND, OWNER
from app.core.errors import AppError
from app.schemas.briefs import Reading
from app.schemas.contracts import Provider
from app.services import agent
from app.services.permissions import verified_insights


@pytest.fixture
def check_batch(monkeypatch):
    monkeypatch.syspath_prepend(str(BACKEND.parent / "scripts"))
    return importlib.import_module("smoke_insights")


@pytest.fixture
def morning(check_batch, tmp_path):
    noon = check_batch.recent_noon()
    config = check_batch.prepare(tmp_path / "sample", noon)
    with check_batch.service(config.paths) as client:
        check_batch.invoke(client, "POST", "session", invite_code=config.read().invite)
        issue = Reading.model_validate(check_batch.invoke(client, "GET", "briefs?cutoff=" + str(noon)))
        assert check_batch.snapshot(client, noon) == check_batch.materials(issue)
        return issue


def test_daily_verification_cannot_use_any_other_material(user, check_batch, morning, monkeypatch):
    monkeypatch.setattr(
        agent, "probe", lambda *_: pytest.fail("no quota check for an unexpected input")
    )
    items = check_batch.materials(morning)
    assert [item.ref for item in items] == ["N1", "N2", "N3", "N4", "N5"]
    assert all(m.category == "public" for m in items)
    assert not any(
        term in str(items)
        for term in ["https://", "语音笔记", "无障碍指南", "RAG", "偏好", "2.1", "27 日"]
    )
    for bad in (
        items[:4],
        items[::-1],
        items + [items[0]],
        [items[0].model_copy(update={"category": "project"}), *items[1:]],
    ):
        with pytest.raises(AppError, match="unexpected_sample"):
            user.state.agent.insight_check(OWNER, bad)
    for changed in [
        {"excerpt": "用户修改后的本地文字"},
        {"received_at": 0},
        {"topic": "弦音-2.1"},
        {"late": True},
        {"state": "withdrawn"},
        {"url": "https://example.org/modified"},
    ]:
        issue = morning.model_copy(deep=True)
        issue.news[0] = issue.news[0].model_copy(update=changed)
        with pytest.raises((AppError, ValueError)):
            check_batch.materials(issue)
    with pytest.raises(SystemExit, match="外部指定"):
        check_batch.once()
    call(user, "jobs", "POST", 422, materials=[m.model_dump() for m in items], provider="chatgpt")
    assert not user.calls and not user.accounts.calls


def test_single_fixture_approval_and_no_fallback(user, check_batch, morning, monkeypatch):
    expected = check_batch.materials(morning)
    settings = user.state.config.read()
    account = user.accounts.current.chatgpt
    monkeypatch.setattr(agent, "probe", lambda _: account.model_copy(update={"state": "unknown"}))
    denied = user.state.agent.insight_check(OWNER, expected)
    with pytest.raises(SystemExit):
        check_batch.preflight(denied, settings, expected)
    seen = []

    def local_only(name):
        seen.append(name)
        return account

    monkeypatch.setattr(agent, "probe", local_only)
    preview = user.state.agent.insight_check(OWNER, expected)
    assert seen == ["chatgpt"] and not user.calls
    check_batch.preflight(preview, settings, expected)
    for broken in [
        {"provider": Provider.API},
        {"provider": Provider.DEEPSEEK},
        {"target": "elsewhere"},
        {"categories": ["project"]},
        {"materials": expected[:4]},
    ]:
        with pytest.raises(SystemExit):
            check_batch.preflight(preview.model_copy(update=broken), settings, expected)
    assert confirm(user, preview.model_dump()).status_code == 202
    result = wait_result(user, preview.model_dump())
    assert result["state"] == "done" and result["usage"]["structure"] == "valid"
    assert len(user.calls) == 1 and verified_insights(user.calls[0].materials) == expected
    assert confirm(user, preview.model_dump()).status_code == 409
    assert len(user.calls) == 1


@pytest.mark.parametrize("path", ["news", "methods", "bookmarks", "preferences"])
def test_insights_require_computer_authentication(context, path):
    call(context, path, status=401)
    assert not context.calls and not context.accounts.calls
