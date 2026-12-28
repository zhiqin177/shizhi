"""Only the active, owner-approved built-in can perform local work. No trusted mailbox needed."""

import pytest
from library_support import call, consent, project
from test_library_ask import QUESTION, A, B
from test_library_ask import add as samples
from test_skill_drafts import LOCAL, ORCA, PUBLIC, ROOT, builtin

from app.services import library_ask, skill_tasks

LOOKUP = ROOT + "/builtin/recall"
PREVIEW = ROOT + "/builtin/preview"
TOPIC = "星芒字幕的断句效果"
SPECIALISTS = [s for s, (_, role, _) in skill_tasks.CATALOG.items() if role == "specialist"]


def intent(user, skill):
    row = builtin(user, skill)
    return {"skill": skill, **consent(row)}


def nothing_sent(user):
    assert not user.calls and not user.accounts.calls
    assert call(user, "skill-tasks") == []
    assert call(user, ROOT)["items"] == []


@pytest.mark.parametrize("skill", SPECIALISTS)
def test_only_plain_public_topic_and_fixed_recipient(user, skill, monkeypatch):
    monkeypatch.setattr(library_ask, "ask", lambda *_: pytest.fail("private lookup"))
    data = intent(user, skill) | {"subject": TOPIC, "public_only": True}
    result = call(user, PREVIEW, "POST", **data)
    assert result["schema_version"] == "skill.builtin.preview.v1" and not result["sent"]
    assert result["skill"] == skill and result["version"] == data["version"]
    assert result["subject"] == TOPIC and result["project_id"] is result["project_version"] is None
    assert result["recipient"] == skill_tasks.ROLES["specialist"]
    assert TOPIC in result["instruction"] and skill_tasks.CATALOG[skill][2] in result["instruction"]
    assert "不读取个人资料" in result["instruction"]
    assert not next(row for row in call(user, "skills") if row["skill"] == skill)["uses"]
    builtin(user, skill, False)
    call(user, PREVIEW, "POST", 409, **data)
    builtin(user, skill)
    call(user, PREVIEW, "POST", 409, **data)
    nothing_sent(user)


@pytest.mark.parametrize(
    "bad,status",
    [
        ({"role": "coordinator"}, 422),
        ({"target": "main"}, 422),
        ({"project_id": "2" * 32}, 422),
        ({"skill": LOCAL}, 422),
        ({"skill": ORCA}, 422),
        ({"subject": "https://example.test/article"}, 422),
        ({"subject": "someone@example.test"}, 422),
        ({"subject": "someone＠example.test"}, 422),
        ({"subject": "ｈｔｔｐｓ：／／example.test"}, 422),
        ({"subject": "other\nrole"}, 422),
        ({"subject": "\u200bfoo"}, 422),
        ({"subject": "<script>"}, 422),
        ({"subject": "a" * 141}, 422),
        ({"public_only": 1}, 422),
        ({"public_only": False}, 409),
        ({"confirm": False}, 422),
    ],
)
def test_rejects_unreviewed_public_request(user, bad, status):
    data = intent(user, PUBLIC) | {"subject": TOPIC, "public_only": True}
    call(user, PREVIEW, "POST", status, **(data | bad))
    nothing_sent(user)


def test_project_scope_bound_to_one_active_version_only(user, monkeypatch):
    monkeypatch.setattr(library_ask, "ask", lambda *_: pytest.fail("private lookup"))
    target = project(user, name="海盐", next_step="这行不可出现在指令中")
    other = project(user, name="松林", follow=False)
    data = intent(user, ORCA) | {"project_id": target["id"], "project_version": target["version"]}
    details = call(user, PREVIEW, "POST", **data)
    assert details["recipient"] == skill_tasks.ROLES["orca"] and not details["sent"]
    assert details["project_id"] == target["id"] and details["project_version"] == target["version"]
    assert "海盐" in details["instruction"] and "松林" not in str(details)
    assert "这行不可出现在指令中" not in str(details) and details["subject"] is None
    for bad, status in [
        ({"role": "specialist"}, 422),
        ({"subject": TOPIC}, 422),
        ({"project_version": target["version"] + 1}, 409),
        ({"project_id": other["id"], "project_version": other["version"]}, 409),
        ({"project_id": "b" * 32}, 404),
    ]:
        call(user, PREVIEW, "POST", status, **(data | bad))
    nothing_sent(user)


def test_research_skill_runs_real_local_search_outside_a_draft(user):
    samples(user, A, B)
    data = intent(user, LOCAL) | {"question": QUESTION}
    result = call(user, LOOKUP, "POST", **data)
    assert result["schema_version"] == "skill.builtin.recall.v1"
    assert not result["sent"] and result["skill"] == LOCAL and result["version"] == data["version"]
    assert result["answer"]["queries"][0] == QUESTION
    assert sorted(x["quote"] for x in result["answer"]["items"]) == sorted([A, B])
    for citation in result["answer"]["items"]:
        reference = call(user, "library/ask/reference", "POST", **citation)
        assert reference["body"][citation["start"] : citation["end"]] == citation["quote"]
    assert next(row for row in call(user, "skills") if row["skill"] == LOCAL)["uses"] == 1
    nothing_sent(user)


@pytest.mark.parametrize(
    "bad,status",
    [
        ({"skill": ORCA}, 422),
        ({"skill": PUBLIC}, 422),
        ({"skill": "anything"}, 422),
        ({"provider": "chatgpt"}, 422),
        ({"project_id": "a" * 32}, 422),
        ({"version": 100}, 409),
        ({"confirm": 1}, 422),
        ({"question": "x" * 141}, 422),
    ],
)
def test_recall_scope_and_consent_precede_search(user, bad, status, monkeypatch):
    monkeypatch.setattr(library_ask, "ask", lambda *_: pytest.fail("must not search"))
    data = intent(user, LOCAL) | {"question": QUESTION}
    call(user, LOOKUP, "POST", status, **(data | bad))
    nothing_sent(user)


@pytest.mark.parametrize("event,status", [("disabled", 409), ("logout", 401), ("preferences", 409)])
def test_no_stale_private_reply_after_scope_change(user, event, status, monkeypatch):
    samples(user, A, B)
    data = intent(user, LOCAL) | {"question": QUESTION}
    search = library_ask.ask
    seen = []

    def interrupt(*args):
        answer = search(*args)
        seen.append(len(answer.items))
        if event == "disabled":
            builtin(user, LOCAL, False)
        elif event == "preferences":
            call(user, "settings/models/retrieval", "PUT", confirm=True, version=1, choice="local")
        else:
            assert user.client.request("DELETE", "/api/v1/session", json={}).status_code == 200
        return answer

    monkeypatch.setattr(library_ask, "ask", interrupt)
    result = call(user, LOOKUP, "POST", status, **data)
    assert seen == [2] and "answer" not in result and A not in str(result) and B not in str(result)


@pytest.mark.parametrize("path", [LOOKUP, PREVIEW])
def test_anonymous_access_rejected(context, path):
    fields = (
        {"skill": LOCAL, "question": QUESTION}
        if path == LOOKUP
        else {"skill": PUBLIC, "subject": TOPIC, "public_only": True}
    )
    call(context, path, "POST", 401, **fields, confirm=True, version=1)
