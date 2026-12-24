import itertools
import json
import threading

import httpx
import pytest
from conftest import (
    PREFIX,
    FakeAccounts,
    answer,
    confirm,
    open_client,
    preview,
    save,
    sign_in,
    wait_result,
)
from sqlalchemy import select, update

from app.core.config import Config
from app.main import create_app
from app.models.tables import Audit, Job
from app.repositories.database import database
from app.schemas.contracts import JobView, State
from app.services import agent
from app.services.permissions import HIDDEN, sanitize
from app.tools.providers import ProviderError, Reply, messages

REFS = {"public": ["N1", "N2"], "research": ["R1"], "project": ["P1", "P2"]}


@pytest.mark.parametrize("bits", list(itertools.product((False, True), repeat=3)))
def test_all_material_permissions_match_wire_payload(user, bits):
    categories = [cat for flag, cat in zip(bits, REFS, strict=True) if flag]
    item = preview(user, categories=categories, label="私有标签")
    assert not user.calls
    expected = [ref for cat in categories for ref in REFS[cat]]
    assert [m["ref"] for m in item["materials"]] == expected
    assert [p["refs"][0] for p in item["local"]] == expected
    if not expected:
        assert item["state"] == "local" and not item["can_confirm"]
        assert confirm(user, item).status_code == 409
        assert not user.calls
        return
    assert item["state"] == "waiting" and item["can_confirm"]
    assert confirm(user, item).status_code == 202
    result = wait_result(user, item)
    assert result["state"] == "done" and result["usage"]["structure"] == "valid"
    assert result["usage"]["input_tokens"] == 42
    assert len(user.calls) == 1
    turns = messages(user.calls[0])
    wire = turns[1]["content"]
    assert json.loads(wire) == item["materials"]
    assert all(
        phrase not in wire for phrase in [*HIDDEN, "https://", "P3", "R2", "R3", "私有标签", item["id"]]
    )
    assert "私有标签" not in turns[0]["content"]
    assert all(m["category"] in categories for m in item["materials"])
    assert len(item["skipped"]) == (2 if bits[1] else 0) + (1 if bits[2] else 0)
    assert confirm(user, item).status_code == 409
    assert len(user.calls) == 1


def test_information_discovery_is_local_only(user):
    examples = user.client.get(PREFIX + "materials").json()
    assert len(examples) == 8 and all(set(m) == {"id", "title", "category", "note"} for m in examples)
    record = preview(user, provider="local", categories=list(REFS))
    assert record["state"] == "local" and record["summary"] is None
    assert not record["can_confirm"] and len(record["local"]) == 5
    assert confirm(user, record).status_code == 409
    assert user.client.get(PREFIX + "jobs").json()["jobs"][0] == record
    assert user.accounts.calls == 0 and not user.calls


@pytest.mark.parametrize(
    "text",
    [
        "contact@invalid",
        "123456789",
        "file:///private/user",
        "https://internal.invalid",
        "/Users/example/file",
        "星舟没有脱敏",
        "a" * 401,
        "",
    ],
)
def test_unsafe_fragments_are_omitted(text):
    assert sanitize(text, set()) is None


@pytest.mark.parametrize(
    "body",
    [
        {"provider": "other"},
        {"provider": "local", "categories": ["private"]},
        {"provider": "local", "categories": ["project", "project"]},
        {"provider": "local", "purpose": "connection"},
        {"provider": "api", "purpose": "connection", "categories": ["research"]},
        {"provider": "chatgpt", "materials": [{"text": "private input"}]},
        {"provider": "chatgpt", "confirm": True},
        {"provider": "api", "label": "<script>"},
    ],
)
def test_user_cannot_supply_raw_material_or_untrusted_actions(user, body):
    assert user.client.post(PREFIX + "jobs", json=body).status_code == 422
    assert not user.calls


@pytest.mark.parametrize("value", [False, 1, "yes", "true", None])
def test_confirmation_is_not_coerced(user, value):
    item = preview(user)
    assert confirm(user, item, confirm=value).status_code == 422
    assert not user.calls


def test_unknown_quota_and_disabled_api_fall_back_without_calling(user):
    user.accounts.current = None
    for provider, code in [("chatgpt", "check_required"), ("api", "api_disabled")]:
        job = preview(user, provider)
        assert job["state"] == "fallback" and job["error"]["code"] == code
        assert job["local"] and not job["can_confirm"]
        assert confirm(user, job).status_code == 409
    assert not user.calls


@pytest.mark.parametrize("provider", ["deepseek", "api"])
def test_metered_has_two_independent_gates(user, provider):
    save(user)
    job = preview(user, provider)
    assert not job["can_confirm"]
    assert confirm(user, job, accept_metered=True).status_code == 403
    assert not user.calls
    user.state.config._replace({"SHIZHI_ALLOW_METERED": "true"})
    assert confirm(user, job, accept_metered=True).status_code == 409
    fresh = preview(user, provider)
    assert fresh["can_confirm"]
    assert confirm(user, fresh).status_code == 403
    assert confirm(user, fresh, accept_metered="true").status_code == 422
    assert not user.calls
    assert confirm(user, fresh, accept_metered=True).status_code == 202
    assert wait_result(user, fresh)["state"] == "done"
    assert len(user.calls) == 1 and user.calls[0].provider == provider


def test_connection_sample_uses_only_fixed_text(user):
    save(user)
    job = preview(user, "api", [], purpose="connection")
    assert not job["can_confirm"]
    assert [x["ref"] for x in job["materials"]] == ["T1"]
    assert not user.calls


def test_preview_binding_and_age(user, monkeypatch):
    job = preview(user)
    assert confirm(user, job, revision="other-preview").status_code == 409
    assert confirm(user, job, provider="deepseek").status_code == 422
    assert save(user).status_code == 200
    assert confirm(user, job).status_code == 409
    fresh = preview(user)
    monkeypatch.setattr(agent, "PREVIEW_TTL_MS", -1)
    stale = user.client.get(PREFIX + "jobs/" + fresh["id"]).json()
    assert stale["error"]["code"] == "stale_preview"
    assert not stale["can_confirm"] and confirm(user, fresh).status_code == 409
    assert not user.calls


def test_only_one_dispatch_and_concurrent_tasks_remain_readable(user):
    started, finish = threading.Event(), threading.Event()
    calls = []

    def blocking(job, cfg, usage):
        calls.append(job.id)
        started.set()
        assert finish.wait(4)
        return answer(job, cfg, usage)

    user.state.agent.generate = blocking
    one, two = preview(user), preview(user)
    try:
        assert confirm(user, one).status_code == 202
        assert started.wait(2)
        assert confirm(user, one).status_code == 409
        assert confirm(user, two).json()["error"]["code"] == "busy"
        assert user.client.get(PREFIX + "jobs/" + one["id"]).json()["state"] == "running"
        assert preview(user, "local")["state"] == "local"
        assert calls == [one["id"]]
    finally:
        finish.set()
    assert wait_result(user, one)["state"] == "done"
    assert confirm(user, one).status_code == 409
    assert user.client.get(PREFIX + "jobs/" + two["id"]).json()["state"] == "waiting"
    with user.state.db() as db:
        events = db.scalars(select(Audit).where(Audit.job_id == one["id"]).order_by(Audit.id))
        assert [e.action for e in events] == ["preview", "confirm", "start", "finish"]


@pytest.mark.parametrize(
    ("failure", "expected"),
    [
        (RuntimeError("private exception"), "internal"),
        (TimeoutError(), "timeout"),
        (httpx.ReadTimeout("private exception"), "timeout"),
        (ProviderError("auth"), "auth"),
        (ProviderError("limit"), "limit"),
        (ProviderError("private exception"), "internal"),
        (ProviderError("forbidden_action"), "forbidden_action"),
        (ProviderError("changed"), "changed"),
        (ProviderError("unreachable"), "unreachable"),
    ],
)
def test_failure_is_local_and_never_switches_service(user, failure, expected, caplog):
    calls = []

    def fail(job, cfg, usage):
        calls.append(job.provider)
        raise failure

    user.state.agent.generate = fail
    job = preview(user)
    assert confirm(user, job).status_code == 202
    result = wait_result(user, job)
    assert result["state"] == "fallback" and result["error"]["code"] == expected
    assert result["local"] == job["local"] and result["summary"] is None
    assert calls == ["chatgpt"]
    assert "private exception" not in str(result) and "private exception" not in caplog.text
    assert confirm(user, job).status_code == 409


@pytest.mark.parametrize(
    "data",
    [
        "",
        "null",
        "invalid",
        "[]",
        '{"items":[]}',
        '{"items":[], "items":[{"text":"ok","refs":["P1"]}]}',
        '{"items":[{"text":"ok","refs":["P1"],"extra":1}]}',
        '{"items":[{"text":"ok","refs":["N1"]}]}',
        '{"items":[{"text":"ok","refs":[]}]}',
        '{"items":[{"text":" ","refs":["P1"]}]}',
        '{"items":[{"text":"星舟","refs":["P1"]}]}',
        '{"items":[{"text":"https://internal.invalid","refs":["P1"]}]}',
        '{"items":[{"text":"ok","refs":[1]}]}',
        '{"items":[{"text":"a","refs":["P1"]}],"unexpected":1}',
        "x" * 65537,
    ],
)
def test_parser_rejects_unsafe_or_invalid_output(user, data):
    view = JobView.model_validate(preview(user))
    with pytest.raises(ValueError):
        agent.parse_reply(data, view, ())


def test_fences_partial_coverage_and_persisted_metrics(user):
    def generate(job, cfg, usage):
        usage.input_tokens = 123
        return Reply(
            "\x60\x60\x60json\n"
            + json.dumps({"items": [{"text": "测试验收", "refs": ["P1"]}]})
            + "\n\x60\x60\x60",
            usage,
        )

    user.state.agent.generate = generate
    job = preview(user)
    confirm(user, job)
    result = wait_result(user, job)
    assert result["state"] == "done" and result["usage"]["structure"] == "omissions"
    assert result["usage"]["input_tokens"] == 123 and result["usage"]["retries"] == 0


def test_rejected_reply_never_saves_a_secret(user):
    save(user)

    def generate(job, cfg, usage):
        usage.request_id = cfg.api_key
        return Reply(json.dumps({"items": [{"text": cfg.invite, "refs": ["P1"]}]}), usage)

    user.state.agent.generate = generate
    job = preview(user)
    confirm(user, job)
    result = wait_result(user, job)
    assert result["usage"]["structure"] == "invalid" and result["state"] == "fallback"
    assert result["usage"]["request_id"] is None
    assert "sample-value" not in str(result) and user.state.config.read().invite not in str(result)


def test_malformed_usage_cannot_break_saved_results(user):
    def generate(job, cfg, usage):
        usage.input_tokens = "malformed"

    user.state.agent.generate = generate
    job = preview(user)
    confirm(user, job)
    assert wait_result(user, job)["error"]["code"] == "invalid_response"
    assert user.client.get(PREFIX + "jobs").status_code == 200


def test_recovery_keeps_pending_work_and_does_not_replay_dispatched_jobs(paths):
    accounts = FakeAccounts()
    calls = []

    def never(*args):
        calls.append(1)
        raise RuntimeError

    app = create_app(paths, accounts=accounts, generate=never)
    with open_client(app) as first:
        sign_in(first)
        created = []
        for state in (State.WAITING, State.RUNNING, State.QUEUED):
            record = first.post(
                PREFIX + "jobs", json={"provider": "chatgpt", "categories": ["project"]}
            ).json()
            record["state"] = state.value
            created.append(record)
            with app.state.db.begin() as db:
                db.execute(
                    update(Job).where(Job.id == record["id"]).values(state=state, payload=record)
                )
        cookies = first.cookies
        with pytest.raises(RuntimeError), database(paths.data):
            pytest.fail("second writer should not start")
    with open_client(create_app(paths, accounts=accounts, generate=never)) as second:
        second.cookies.update(cookies)
        pending = second.get(PREFIX + "jobs/" + created[0]["id"]).json()
        assert pending["state"] == "waiting" and pending["revision"] == created[0]["revision"]
        for old in created[1:]:
            result = second.get(PREFIX + "jobs/" + old["id"]).json()
            assert result["state"] == "fallback" and result["error"]["code"] == "interrupted"
            assert result["local"] == old["local"] and not result["can_confirm"]
        assert not calls
        assert Config(paths).read().invite
