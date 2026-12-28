"""The only executable custom Skill uses a built-in local lookup, never an external recipient."""

import pytest
from library_support import call
from test_library_ask import QUESTION, A, B
from test_library_ask import add as samples
from test_skill_drafts import LOCAL, add, builtin, path, toggle

from app.services import library_ask


def ready(user, skill=LOCAL):
    parent = builtin(user, skill=skill)
    card = toggle(user, add(user, skill, question=QUESTION))
    return card, dict(
        version=card["version"], skill_version=parent["version"], question=QUESTION, confirm=True
    )


def uses(user):
    return next(x["uses"] for x in call(user, "skills") if x["skill"] == LOCAL)


def test_user_approved_problem_searches_owner_data_with_exact_citations(user):
    samples(user, A, B)
    card, request = ready(user)
    before = uses(user)
    assert (
        call(user, path(card) + "/preview", "POST", confirm=True, version=card["version"])["sent"]
        is False
    )
    assert uses(user) == before
    result = call(user, path(card) + "/recall", "POST", **request)
    assert result["id"] == card["id"] and result["skill_version"] == request["skill_version"]
    assert result["version"] == card["version"] and result["schema_version"] == "skill.recall.v1"
    assert result["sent"] is False and result["answer"]["status"] == "evidence"
    assert sorted(i["quote"] for i in result["answer"]["items"]) == sorted([A, B])
    for i in result["answer"]["items"]:
        ref = call(user, "library/ask/reference", "POST", **i)
        assert ref["body"][i["start"] : i["end"]] == i["quote"]
    assert uses(user) == before + 1 and not user.calls and not user.accounts.calls


@pytest.mark.parametrize(
    "patch,code",
    [
        ({"confirm": 1}, 422),
        ({"confirm": False}, 422),
        ({"skill_version": 0}, 422),
        ({"skill_version": 100}, 409),
        ({"question": "另一句话"}, 409),
        ({"version": 300}, 409),
        ({"project_id": "b" * 32}, 422),
        ({"tool": "external"}, 422),
        ({"provider": "api"}, 422),
    ],
)
def test_requires_the_exact_owner_approved_query(user, patch, code, monkeypatch):
    card, request = ready(user)
    monkeypatch.setattr(library_ask, "ask", lambda *_: pytest.fail("no lookup"))
    call(user, path(card) + "/recall", "POST", code, **(request | patch))
    assert uses(user) == 0 and not user.calls


@pytest.mark.parametrize(
    "skill", ["open-technology", "model-evaluation", "ai-products", "pm-practice", "project-progress"]
)
def test_nonlocal_category_cannot_use_private_evidence(user, skill, monkeypatch):
    card, request = ready(user, skill)
    monkeypatch.setattr(library_ask, "ask", lambda *_: pytest.fail("no lookup"))
    call(user, path(card) + "/recall", "POST", 409, **request)
    assert uses(user) == 0 and not user.calls


@pytest.mark.parametrize("event", ["parent", "draft", "logout"])
def test_rechecks_before_returning_any_private_evidence(user, monkeypatch, event):
    samples(user, A, B)
    card, request = ready(user)
    original = library_ask.ask
    seen = []

    def pause(*args):
        answer = original(*args)
        seen.append(len(answer.items))
        if event == "parent":
            builtin(user, enabled=False)
        elif event == "draft":
            toggle(user, card, False)
        else:
            # The desktop transport requires JSON even on DELETE. A rejected
            # empty request must not count as logging out.
            denied = user.client.delete("/api/v1/session")
            assert denied.status_code == 415 and denied.json()["error"]["code"] == "json_only"
            assert user.client.request("DELETE", "/api/v1/session", json={}).status_code == 200
        return answer

    monkeypatch.setattr(library_ask, "ask", pause)
    result = call(user, path(card) + "/recall", "POST", 401 if event == "logout" else 409, **request)
    assert seen == [2] and "answer" not in result and A not in str(result) and B not in str(result)
    assert not user.calls
