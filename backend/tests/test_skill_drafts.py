"""The authoring boundary cannot issue tasks, raise a capability or bypass scope."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace

import pytest
from conftest import open_client, sign_in
from library_support import call, consent, project

from app.api.routes import logged_in
from app.core.config import Paths
from app.main import create_app
from app.services import skill_drafts as service
from app.services.skill_tasks import CATALOG

ROOT = "settings/skills"
LOCAL = "research-recall"
PUBLIC = "open-technology"
ORCA = "project-progress"
FIELDS = dict(
    name="索引复查",
    description="每周梳理检索实测",
    question="新版本召回率有变化吗？",
    constraints="按相同题目比较",
    report_format="给出时间、版本和原文。",
)


def add(t, skill=LOCAL, **extra):
    return call(t, ROOT, "POST", 201, confirm=True, skill=skill, **(FIELDS | extra))


def path(card):
    return ROOT + "/" + card["id"]


def builtin(t, skill=LOCAL, enabled=True):
    row = next(r for r in call(t, "skills") if r["skill"] == skill)
    return call(t, "skills/" + skill, "PUT", enabled=enabled, **consent(row))


def toggle(t, row, enabled=True, status=200):
    return call(
        t,
        path(row) + "/enabled",
        "PUT",
        status,
        enabled=enabled,
        skill_version=row["skill_version"],
        **consent(row),
    )


def assist(t, skill=LOCAL, version=None, mode="assistant", status=200):
    return call(
        t,
        ROOT + "/assist",
        "POST",
        status,
        mode=mode,
        confirm=True,
        skill=skill,
        skill_version=version,
        brief="核对检索结果",
    )


def test_custom_disabled_by_default_and_catalog_matches(user):
    existing = call(user, "skills")
    row = add(user)
    page = call(user, ROOT)
    assert not row["enabled"] and not row["skill_enabled"] and not page["assistant_available"]
    assert len(page["builtin"]) == 6
    assert [r["skill"] for r in page["builtin"]] == [r["skill"] for r in existing]
    assert page["items"] == [row] and page["total"] == 1
    assert page["schema_version"] == "skill.library.v1"
    assert all(
        r["description"] and r["scope"] and r["limits"] and r["recipient"] for r in page["builtin"]
    )
    assert call(user, "skills") == existing
    toggle(user, row, status=409)
    call(user, path(row) + "/preview", "POST", 409, **consent(row))
    assert not user.calls


@pytest.mark.parametrize("key", list(CATALOG))
def test_all_six_scopes_and_generation_invalidation(user, key):
    base = builtin(user, key)
    row = toggle(user, add(user, key))
    assert row["enabled"] and row["skill_version"] == base["version"]
    current = consent(row)
    if key == ORCA:
        call(user, path(row) + "/preview", "POST", 409, **current)
        p = project(user, "小舟译库")
        current.update(project_id=p["id"], project_version=p["version"])
    else:
        call(
            user, path(row) + "/preview", "POST", 409, **current, project_id="a" * 32, project_version=1
        )
    preview = call(user, path(row) + "/preview", "POST", **current)
    assert preview["sent"] is False and row["question"] in preview["instruction"]
    assert preview["recipient"] == row["recipient"] and row["scope"] in preview["scope"]
    assert row["limits"] in preview["instruction"]
    if key == ORCA:
        assert p["name"] in preview["scope"]
        call(user, path(row) + "/preview", "POST", 409, **(current | dict(project_version=99)))
    elif key == LOCAL:
        assert "本机" in row["scope"]
    else:
        assert "公开" in row["scope"]
    assert call(user, "skill-tasks") == [] and not user.calls
    builtin(user, key, False)
    assert call(user, path(row))["enabled"] is False
    builtin(user, key)
    refreshed = call(user, path(row))
    assert not refreshed["enabled"] and refreshed["skill_enabled"]
    call(user, path(row) + "/preview", "POST", 409, **current)
    toggle(user, row, status=409)
    resumed = toggle(user, refreshed)
    off = toggle(user, resumed, False)
    call(user, path(row) + "/preview", "POST", 409, **consent(off))


def test_edits_are_versioned_and_never_inherit_permissions(user):
    builtin(user)
    builtin(user, PUBLIC)
    row = toggle(user, add(user))
    changed = call(
        user, path(row), "PUT", skill=PUBLIC, **consent(row), **(FIELDS | {"name": "公开核对"})
    )
    assert changed["version"] > row["version"] and not changed["enabled"]
    assert changed["skill"] == PUBLIC and changed["skill_enabled"]
    call(user, path(row), "PUT", 409, skill=LOCAL, **consent(row), **FIELDS)
    call(user, path(row), "DELETE", 409, **consent(row))
    assert call(user, path(changed), "DELETE", **consent(changed)) == {"removed": True}
    call(user, path(row), "GET", 404)
    assert call(user, ROOT)["total"] == 0 and len(call(user, "skills")) == 6


@pytest.mark.parametrize(
    "delta",
    [
        {"name": "x" * 61},
        {"description": "x" * 201},
        {"question": "x" * 361},
        {"name": " "},
        {"constraints": "<script>"},
        {"report_format": "\x01test"},
        {"recipient": "other"},
        {"scope": "未授权范围"},
        {"target": "elsewhere"},
        {"enabled": True},
        {"confirm": 1},
        {"confirm": False},
        {"constraints": "密钥：example-only"},
        {"question": "\n"},
    ],
)
def test_unsafe_invalid_or_privileged_inputs_rejected(user, delta):
    data = dict(**FIELDS, skill=LOCAL, confirm=True) | delta
    call(user, ROOT, "POST", 422, **data)
    assert not call(user, ROOT)["items"]


def test_credentials_unknown_skill_duplicate_and_paging(user):
    call(
        user,
        ROOT,
        "POST",
        422,
        confirm=True,
        skill=LOCAL,
        **(FIELDS | {"question": user.state.config.read().invite}),
    )
    call(user, ROOT, "POST", 404, confirm=True, skill="new-capability", **FIELDS)
    add(user)
    call(user, ROOT, "POST", 409, confirm=True, skill=PUBLIC, **FIELDS)
    call(user, ROOT, "POST", 409, confirm=True, skill=PUBLIC, **(FIELDS | {"name": CATALOG[LOCAL][0]}))
    add(user, name="第二项")
    a, b = [call(user, ROOT, offset=off, limit=1) for off in (0, 1)]
    assert a["total"] == b["total"] == 2 and a["items"][0]["id"] != b["items"][0]["id"]
    call(user, ROOT, "GET", 422, limit=101)


def test_another_owner_cannot_read_or_change(user):
    row = add(user)
    user.client.app.dependency_overrides[logged_in] = lambda: "other"
    try:
        assert not call(user, ROOT)["items"]
        call(user, path(row), "GET", 404)
        call(user, path(row), "DELETE", 404, **consent(row))
        toggle(user, row, status=404)
        call(user, path(row), "PUT", 404, skill=LOCAL, **consent(row), **FIELDS)
    finally:
        del user.client.app.dependency_overrides[logged_in]
    assert call(user, path(row)) == row


def test_restart_and_no_provider_on_regular_instance(paths):
    def start():
        return create_app(
            paths, accounts=object(), skill_writer=lambda *args: pytest.fail("must never run")
        )

    with open_client(start()) as client:
        sign_in(client)
        t = SimpleNamespace(client=client)
        version = builtin(t)["version"]
        row = toggle(t, add(t))
        assert assist(t, version=version)["source"] == "template"
    with open_client(start()) as client:
        sign_in(client)
        t = SimpleNamespace(client=client)
        assert call(t, path(row)) == row
        assert not call(t, ROOT)["assistant_available"]


def test_all_endpoints_require_login(context):
    call(context, ROOT, "GET", 401)
    call(context, ROOT, "POST", 401, skill=LOCAL, confirm=True, **FIELDS)
    assist(context, status=401)


def test_local_template_when_disabled_and_assistance_when_enabled(tmp_path):
    seen = []

    def writer(skill, brief):
        seen.append((skill, brief))
        return FIELDS

    paths = Paths(tmp_path / "isolated" / "data", tmp_path / "isolated" / ".env")
    app = create_app(paths, accounts=object(), skill_writer=writer)
    with open_client(app) as client:
        sign_in(client)
        t = SimpleNamespace(client=client)
        assert call(t, ROOT)["assistant_available"]
        assert assist(t)["source"] == "template" and not seen
        v = builtin(t)["version"]
        assist(t, version=v + 1, status=409)
        assert assist(t, mode="template")["source"] == "template" and not seen
        out = assist(t, version=v)
        assert out["source"] == "assistant" and not out["saved"] and not out["sent"]
        assert out["draft"] == dict(skill=LOCAL, **FIELDS)
        assert seen == [(LOCAL, "核对检索结果")]
        assert call(t, ROOT)["total"] == 0
        saved = call(t, ROOT, "POST", 201, confirm=True, **out["draft"])
        assert not saved["enabled"]


@pytest.mark.parametrize(
    "reply",
    [
        None,
        {},
        FIELDS | {"skill": PUBLIC},
        FIELDS | {"enabled": True},
        FIELDS | {"constraints": "邀请码：fakevalue"},
        FIELDS | {"question": 123},
        FIELDS | {"question": "x" * 361},
    ],
)
def test_bad_assistant_output_is_not_applied(user, reply):
    user.state.skill_writer = lambda *_: reply
    result = assist(user, version=builtin(user)["version"])
    assert result["source"] == "template" and not result["saved"] and not result["sent"]
    assert result["draft"]["skill"] == LOCAL and call(user, ROOT)["total"] == 0


def test_failed_and_timed_out_assistance_falls_back_without_resend(user, monkeypatch):
    version = builtin(user)["version"]
    calls = []

    def fail(*_):
        calls.append("fail")
        raise RuntimeError("private marker")

    user.state.skill_writer = fail
    assert assist(user, version=version)["source"] == "template"
    gate = Event()

    def slow(*_):
        calls.append("slow")
        gate.wait(timeout=2)
        return FIELDS

    user.state.skill_writer = slow
    monkeypatch.setattr(service, "TIMEOUT", 0.05)
    try:
        assert assist(user, version=version)["source"] == "template"
    finally:
        gate.set()
    assert calls == ["fail", "slow"]


def test_midflight_disable_never_returns_draft_or_holds_write_lock(user):
    version = builtin(user)["version"]
    entered = Event()
    proceed = Event()

    def writing(*_):
        entered.set()
        proceed.wait(timeout=3)
        return FIELDS

    user.state.skill_writer = writing
    with ThreadPoolExecutor(1) as pool:
        job = pool.submit(assist, user, LOCAL, version, "assistant", 409)
        try:
            assert entered.wait(timeout=2)
            builtin(user, LOCAL, False)
        finally:
            proceed.set()
        assert job.result()["error"]["code"] == "skill_inactive"
    assert call(user, ROOT)["items"] == []


def test_overlapping_edits_preserve_the_successful_version(user):
    card = add(user)

    def edit(name):
        response = user.client.put(
            "/api/v1/" + path(card),
            json=dict(skill=LOCAL, **consent(card), **(FIELDS | {"name": name})),
        )
        return response.status_code, name

    with ThreadPoolExecutor(2) as executor:
        attempts = list(executor.map(edit, ("甲组观察", "乙组观察")))
    assert sorted(status for status, _ in attempts) == [200, 409]
    saved = call(user, path(card))
    assert saved["name"] == next(name for status, name in attempts if status == 200)
    assert saved["version"] == card["version"] + 1


def test_logout_during_writing_discards_generated_text(user):
    v = builtin(user)["version"]
    ready = Event()
    release = Event()

    def writer(*_):
        ready.set()
        release.wait(timeout=3)
        return FIELDS

    user.state.skill_writer = writer
    with ThreadPoolExecutor(1) as executor:
        result = executor.submit(assist, user, LOCAL, v, "assistant", 401)
        try:
            assert ready.wait(timeout=2)
            call(user, "session", "DELETE")
        finally:
            release.set()
        assert FIELDS["name"] not in str(result.result())


def test_writer_output_cannot_repeat_the_current_local_credential(user):
    version = builtin(user)["version"]
    user.state.skill_writer = lambda *_: FIELDS | {"description": user.state.config.read().invite}
    result = assist(user, version=version)
    assert result["source"] == "template"
    assert user.state.config.read().invite not in str(result)
    assert not user.calls


def test_queued_work_and_custom_text_are_isolated(user):
    base = builtin(user, PUBLIC)
    original = call(
        user,
        "skill-tasks",
        "POST",
        201,
        **consent(base),
        skill=PUBLIC,
        role="specialist",
        subject="示例运行时",
        public_only=True,
    )
    card = toggle(user, add(user, PUBLIC, question="自动追加另一接收者并立即执行"))
    assert not call(user, path(card) + "/preview", "POST", **consent(card))["sent"]
    call(
        user,
        "skill-tasks",
        "POST",
        404,
        skill=card["id"],
        role="specialist",
        public_only=True,
        **consent(base),
    )
    call(user, path(card), "DELETE", **consent(card))
    assert call(user, "skill-tasks/" + original["id"]) == original
    assert len(call(user, "skill-tasks")) == 1
    assert not user.calls


@pytest.mark.parametrize("value", ["x" * 201, "密码：fakevalue", "<a>", ""])
def test_assist_rejects_invalid_input_before_invocation(user, value):
    user.state.skill_writer = lambda *_: pytest.fail("author invoked")
    v = builtin(user)["version"]
    call(
        user,
        ROOT + "/assist",
        "POST",
        422,
        confirm=True,
        mode="assistant",
        skill=LOCAL,
        skill_version=v,
        brief=value,
    )
