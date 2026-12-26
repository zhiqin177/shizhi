"""FR7 authorization across preview, scheduling, dispatch and local fallback.

All endpoints are fictional. A manual executor makes the interval before a
worker starts observable without sleeping or launching any external process.
"""

import time
from contextlib import contextmanager
from types import SimpleNamespace

import httpx
import pytest
from conftest import confirm, preview, save
from library_support import call
from test_organizer import SOURCE, before, response, result, seed, send

from app.models import library
from app.services import agent
from app.tools import providers
from app.tools.providers import chatgpt as subscription_transport


@pytest.fixture
def run(user, monkeypatch):
    clock = SimpleNamespace(now=1_800_000_000_000)
    wall = SimpleNamespace(
        time=lambda: clock.now / 1000,
        time_ns=lambda: clock.now * 1_000_000,
        monotonic=time.monotonic,
    )
    monkeypatch.setattr(agent, "time", wall)
    monkeypatch.setattr(library, "time", wall)
    queue, sent = [], []
    monkeypatch.setattr(user.state.agent.pool, "submit", lambda fn, *args: queue.append((fn, args)))

    def simulate(*args, **kwargs):
        sent.append("subscription")
        return response(*args, **kwargs)

    monkeypatch.setattr(providers, "chatgpt", simulate)

    def create(route):
        return before(user, item) if route == "organizer" else preview(user, categories=["project"])

    def dispatch():
        assert len(queue) == 1
        fn, args = queue.pop()
        fn(*args)

    def approve(route, job, expected):
        if route == "organizer":
            send(user, job, expected)
        else:
            assert confirm(user, job).status_code == expected

    item = seed(user)
    # A slight wall-clock rollback must not put the original report in the future.
    clock.now += 60_000
    return SimpleNamespace(
        clock=clock,
        queue=queue,
        sent=sent,
        create=create,
        approve=approve,
        dispatch=dispatch,
        item=item,
    )


def check_local(user, route, initial):
    for _ in range(2):
        after = call(user, route + "/" + initial["id"])
        assert not after["can_confirm"] and not after["summary"] and after["error"]
        assert after["materials"] == initial["materials"]
        if route == "jobs":
            assert after["local"] == initial["local"]
        else:
            (story,) = call(user, "home")["daily"]
            assert story["summary"] == SOURCE and story["evidence"]["origin_ids"]
            assert not story["note"]
    return after


@pytest.mark.parametrize("route", ["jobs", "organizer"])
@pytest.mark.parametrize("when", ["waiting", "queued"])
@pytest.mark.parametrize("age", [-1, agent.PREVIEW_TTL_MS, agent.PREVIEW_TTL_MS + 1])
def test_invalid_age_prevents_first_dispatch_and_retains_local_source(user, run, route, when, age):
    job = run.create(route)
    assert job["can_confirm"] and job["created_at"] == run.clock.now
    if when == "queued":
        run.approve(route, job, 202)
    run.clock.now += age
    if when == "queued":
        run.dispatch()
    else:
        run.approve(route, job, 409)
    assert not run.sent and not user.calls and not run.queue
    assert check_local(user, route, job)["error"]["code"] == "stale_preview"
    run.approve(route, job, 409)


@pytest.mark.parametrize("route", ["jobs", "organizer"])
def test_just_inside_preview_window_still_allows_one_dispatch(user, run, route):
    job = run.create(route)
    run.clock.now += agent.PREVIEW_TTL_MS - 1
    run.approve(route, job, 202)
    run.dispatch()
    after = call(user, route + "/" + job["id"])
    assert after["state"] == "done" and after["summary"]
    run.approve(route, job, 409)
    assert len(user.calls) + len(run.sent) == 1


@pytest.mark.parametrize("route", ["jobs", "organizer"])
def test_queue_failure_becomes_local_fallback_without_retry(user, run, monkeypatch, route):
    job = run.create(route)

    def reject(*args):
        raise RuntimeError("simulated worker failure")

    with monkeypatch.context() as patch:
        patch.setattr(user.state.agent.pool, "submit", reject)
        path = route + "/" + job["id"] + "/confirm"
        status = user.client.post(
            "/api/v1/" + path, json={"revision": job["revision"], "confirm": True}
        ).status_code
    current = call(user, route + "/" + job["id"])
    assert (status, current["state"]) == (503, "fallback")
    assert check_local(user, route, job)["state"] == "fallback"
    run.approve(route, job, 409)
    assert not run.sent and not user.calls and not run.queue
    fresh = run.create(route)
    assert fresh["id"] != job["id"]
    run.approve(route, fresh, 202)
    run.dispatch()
    assert len(user.calls) + len(run.sent) == 1


@pytest.mark.parametrize("change", ["destination", "model", "credential", "clear", "roundtrip"])
@pytest.mark.parametrize("when", ["waiting", "queued"])
def test_api_changes_retire_old_grant_even_after_returning_to_same_service(user, run, change, when):
    # Only the temporary instance has this setting. Its transport is an in-process fake.
    user.state.config._replace({"SHIZHI_ALLOW_METERED": "true"})
    assert save(user).status_code == 200
    job = preview(user, "api", ["project"])
    assert job["can_confirm"] and all(m["category"] == "project" for m in job["materials"])
    if when == "queued":
        assert confirm(user, job, accept_metered=True).status_code == 202
    if change in ("destination", "roundtrip"):
        assert save(user, base_url="https://other.example/v1").status_code == 200
        if change == "roundtrip":
            assert save(user).status_code == 200
    elif change == "clear":
        call(user, "settings/api", "DELETE", revision=call(user, "settings")["revision"], confirm=True)
    elif change == "model":
        assert save(user, model="unit-other").status_code == 200
    else:
        assert save(user, api_key="invalid-sample-key").status_code == 200
    if when == "queued":
        run.dispatch()
    assert confirm(user, job, accept_metered=True).status_code == 409
    after = check_local(user, "jobs", job)
    assert after["error"]["code"] == ("changed" if when == "queued" else "stale_preview")
    assert not user.calls and not run.sent and not run.queue


@pytest.mark.parametrize("change", ["config", "revision", "withdrawn", "timeout"])
def test_organizer_rechecks_changed_source_or_configuration_before_delivery(
    user, run, monkeypatch, change
):
    job = run.create("organizer")
    run.approve("organizer", job, 202)
    key = run.item["id"]
    if change == "config":
        assert save(user).status_code == 200
    elif change == "revision":
        call(
            user,
            f"news/{key}/evidence",
            "PUT",
            version=1,
            confirm=True,
            topic="弦音 2.0",
            kind="benchmark",
            facts={"task": "转写", "result": "更正后的结论"},
        )
    elif change == "withdrawn":
        call(user, f"news/{key}", "DELETE", confirm=True, version=1)
    else:

        def timeout(*args, **kwargs):
            run.sent.append("subscription")
            raise TimeoutError()

        monkeypatch.setattr(providers, "chatgpt", timeout)
    run.dispatch()
    final = result(user, job)
    assert final["state"] == "fallback" and not final["summary"]
    if change in ("withdrawn", "revision"):
        assert final["error"]["code"] == "source_changed" and not final["materials"]
    else:
        assert check_local(user, "organizer", job)["error"]["code"] == (
            "changed" if change == "config" else "timeout"
        )
    assert not user.calls and len(run.sent) == (change == "timeout")
    run.approve("organizer", job, 409)
    assert not run.queue


@pytest.mark.parametrize("step", ["resolve", "retry"])
@pytest.mark.parametrize("mutation", ["expired", "changed"])
def test_configuration_or_time_change_before_http_request_stops_delivery(
    user, run, monkeypatch, step, mutation
):
    user.state.config._replace({"SHIZHI_ALLOW_METERED": "true"})
    assert save(user).status_code == 200
    current = preview(user, "api", ["project"])
    attempts = []

    def invalidate():
        if mutation == "changed":
            user.state.config._replace({"MODEL_NAME": "sample-next"})
        else:
            run.clock.now += agent.PREVIEW_TTL_MS + 1

    async def fake_address(base):
        if step == "resolve":
            invalidate()
        return "https://mock.example/test", "mock.example", "mock.example"

    def handler(_request):
        attempts.append(1)
        if step == "retry" and len(attempts) == 1:
            invalidate()
            raise httpx.ConnectError("no connection")
        return httpx.Response(503)

    original = httpx.AsyncClient

    def fake_http(**kwargs):
        return original(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(providers, "api_address", fake_address)
    monkeypatch.setattr(providers.httpx, "AsyncClient", fake_http)
    monkeypatch.setattr(user.state.agent, "generate", providers.generate)
    assert confirm(user, current, accept_metered=True).status_code == 202
    run.dispatch()
    assert len(attempts) == (step == "retry")
    after = check_local(user, "jobs", current)
    assert after["error"]["code"] == ("changed" if mutation == "changed" else "stale_preview")
    assert after["usage"]["retries"] == 0
    assert after["usage"]["attempted"] == bool(attempts)
    assert not run.sent and not user.calls


@pytest.mark.parametrize("route", ["organizer", "jobs"])
@pytest.mark.parametrize("mutation", ["expired", "changed", "exhausted", "model"])
def test_subscription_preparation_does_not_transfer_authority(user, run, monkeypatch, route, mutation):
    job = run.create(route)
    attempts = []

    def inspect(_):
        account = user.accounts.current.chatgpt.model_copy()
        if mutation == "model":
            account.model = "other-subscription-model"
        if mutation == "exhausted":
            account.state = "exhausted"
        return account

    @contextmanager
    def no_process(*args, **kwargs):
        if mutation == "expired":
            run.clock.now += agent.PREVIEW_TTL_MS + 1
        if mutation == "changed":
            user.state.config._replace({"SHIZHI_CHATGPT_MODEL": "other-subscription-model"})

        def record(_payload):
            attempts.append(1)
            raise TimeoutError()

        yield SimpleNamespace(send=record)

    monkeypatch.setattr(providers, "chatgpt", subscription_transport)
    monkeypatch.setattr(providers, "probe", inspect)
    monkeypatch.setattr(providers, "executable", lambda _: "fictional")
    monkeypatch.setattr(providers, "client", no_process)
    monkeypatch.setattr(user.state.agent, "generate", providers.generate)
    run.approve(route, job, 202)
    run.dispatch()
    assert not attempts and not run.sent and not user.calls
    assert (
        check_local(user, route, job)["error"]["code"]
        == {"expired": "stale_preview", "changed": "changed", "exhausted": "limit", "model": "changed"}[
            mutation
        ]
    )


def test_source_changed_during_subscription_preflight_is_not_delivered(user, run, monkeypatch):
    from app.models.insights import Article
    from app.repositories.owned import writing

    attempts = []

    @contextmanager
    def no_process(*args, **kwargs):
        with writing(user.state.db) as db:
            db.get(Article, run.item["id"]).version += 1

        def record(_payload):
            attempts.append(1)
            raise TimeoutError()

        yield SimpleNamespace(send=record)

    monkeypatch.setattr(providers, "chatgpt", subscription_transport)
    monkeypatch.setattr(providers, "probe", lambda _: user.accounts.current.chatgpt)
    monkeypatch.setattr(providers, "executable", lambda _: "fictional")
    monkeypatch.setattr(providers, "client", no_process)
    job = run.create("organizer")
    run.approve("organizer", job, 202)
    run.dispatch()
    assert not attempts
    final = result(user, job)
    assert final["error"]["code"] == "source_changed" and not final["materials"]


def test_metered_client_preparation_cannot_outlive_grant(user, run, monkeypatch):
    from app.tools import accounts

    attempts = []

    @contextmanager
    def no_process(*args):
        run.clock.now += agent.PREVIEW_TTL_MS + 1

        def record(_payload):
            attempts.append(1)
            raise TimeoutError()

        yield SimpleNamespace(send=record)

    monkeypatch.setattr(providers, "executable", lambda _: "fictional")
    monkeypatch.setattr(providers, "probe", lambda _: user.accounts.current.deepseek)
    monkeypatch.setattr(accounts, "client", no_process)
    monkeypatch.setattr(user.state.agent, "generate", providers.generate)
    user.state.config._replace({"SHIZHI_ALLOW_METERED": "true"})
    job = preview(user, "deepseek", ["project"])
    assert confirm(user, job, accept_metered=True).status_code == 202
    run.dispatch()
    assert not attempts
    after = check_local(user, "jobs", job)
    assert after["error"]["code"] == "stale_preview"
    assert not after["usage"]["attempted"]
