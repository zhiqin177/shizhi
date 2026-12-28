"""Paid eligibility and provider setup, with temporary files and an in-process fake only."""

import stat
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import PREFIX, FakeAccounts, confirm, open_client, preview, save, sign_in, wait_result
from library_support import call
from sqlalchemy import select
from test_authoring_runtime import BASE, enable, model

from app.core.config import Config
from app.core.errors import AppError
from app.main import create_app
from app.models.tables import Audit
from app.schemas.contracts import SaveAPI, SetMetered

METERED = "settings/metered"


def change(user, cfg, enabled, expected=200):
    return call(user, METERED, "PUT", expected, revision=cfg["revision"], enabled=enabled, confirm=True)


def test_only_signed_in_local_settings_can_change_fees(context):
    data = dict(revision=context.state.config.read().public.revision, enabled=True, confirm=True)
    client = context.client
    assert client.put(PREFIX + METERED, json=data).status_code == 401
    sign_in(client)
    for headers in (
        {"Origin": "https://foreign.invalid"},
        {"Sec-Fetch-Site": "cross-site"},
        {"X-Shizhi-Action": ""},
    ):
        assert client.put(PREFIX + METERED, json=data, headers=headers).status_code == 403
    for method in ("POST", "PATCH", "DELETE", "GET"):
        assert client.request(method, PREFIX + METERED, json=data).status_code == 405
    assert client.put(PREFIX + METERED + "?confirm=true", json=data).status_code == 422
    assert not call(context, "settings")["metered_allowed"]
    assert not context.calls and not context.accounts.calls


def test_demo_cannot_change_paid_setting_even_with_correct_confirmation(paths):
    with open_client(create_app(paths, demonstration=True, accounts=FakeAccounts())) as client:
        sign_in(client)
        before = client.get(PREFIX + "settings").json()
        data = dict(revision=before["revision"], enabled=True, confirm=True)
        r = client.put(PREFIX + METERED, json=data)
        assert r.status_code == 403 and r.json()["error"]["code"] == "demo_only"
        assert client.get(PREFIX + "settings").json() == before


def test_precise_consent_and_enabled_required(user):
    before = call(user, "settings")
    request = dict(revision=before["revision"], enabled=True, confirm=True)
    for missing in request:
        call(user, METERED, "PUT", 422, **{k: v for k, v in request.items() if k != missing})
    for field, bad in (
        ("confirm", [False, None, "true", 1]),
        ("enabled", [0, 1, "false", "true", None]),
        ("revision", [None, ""]),
        ("accept_metered", [True]),
        ("owner_id", ["another-owner"]),
        ("api_key", ["dummy"]),
    ):
        for invalid in bad:
            call(user, METERED, "PUT", 422, **(request | {field: invalid}))
    assert call(user, "settings") == before
    assert not user.calls and not user.accounts.calls


def test_policy_and_api_are_independent_and_persist_without_exposing_secrets(user, caplog):
    config = user.state.config
    config._replace({"UNRELATED_LOCAL_VALUE": "preserved"})
    off = call(user, "settings")
    assert not off["metered_allowed"] and not off["enabled"]
    allowed = change(user, off, True)
    assert allowed["metered_allowed"] and not allowed["enabled"] and not allowed["has_key"]
    assert change(user, allowed, True) == allowed
    assert save(user, revision=off["revision"]).status_code == 409
    configured = save(user).json()
    assert configured["enabled"] and configured["metered_allowed"]
    assert change(user, allowed, False, 409)["error"]["code"] == "stale_preview"
    assert call(user, "settings") == configured
    disabled = save(user, api_key=None, enabled=False).json()
    assert not disabled["enabled"] and disabled["has_key"] and disabled["metered_allowed"]
    assert not preview(user, "api")["can_confirm"]
    restored = save(user, api_key=None, enabled=True).json()
    assert restored["enabled"] and restored["metered_allowed"]
    denied = change(user, restored, False)
    assert not denied["metered_allowed"] and denied["enabled"]
    assert not preview(user, "api")["can_confirm"]
    assert denied["revision"] != off["revision"]
    for item in (allowed, configured, restored, denied):
        assert "sample-value" not in str(item)
        assert "api_key" not in item and "invite" not in item
    assert "sample-value" not in caplog.text
    assert stat.S_IMODE(user.paths.env.stat().st_mode) == 0o600
    restarted = Config(user.paths)
    assert restarted.read().public.model_dump() == denied
    assert restarted.read().api_key == "sample-value"
    assert restarted._values()["UNRELATED_LOCAL_VALUE"] == "preserved"
    with user.state.db() as db:
        events = db.scalars(select(Audit).where(Audit.action == "metered_policy")).all()
        assert events[0].result == "enabled" and events[-1].result == "disabled"
    assert not user.calls and not user.accounts.calls


def test_restart_with_existing_authorization_never_enables_a_model(paths):
    config = Config(paths)
    config._replace({"SHIZHI_ALLOW_METERED": "true"})
    for enabled in (True, False):
        with open_client(create_app(paths, accounts=FakeAccounts())) as client:
            sign_in(client)
            cfg = client.get(PREFIX + "settings").json()
            assert cfg["metered_allowed"] is enabled
            assert not cfg["enabled"] and not cfg["has_key"]
            if enabled:
                data = dict(revision=cfg["revision"], enabled=False, confirm=True)
                assert client.put(PREFIX + METERED, json=data).status_code == 200


def test_permissions_overview_tracks_each_decision_without_exposing_api_details(user):
    def check(metered, api):
        data = call(user, "reading/space/permissions")
        for field, expected in (("metered", metered), ("api", api)):
            assert sum(item["key"] == field for item in data["allowed"]) == int(expected)
            assert sum(item["key"] == field for item in data["blocked"]) == int(not expected)
        assert "sample-value" not in str(data) and "api.example.com" not in str(data)

    check(False, False)
    cfg = save(user).json()
    check(False, True)
    change(user, cfg, True)
    check(True, True)
    stopped = save(user, enabled=False, api_key=None).json()
    check(True, False)
    change(user, stopped, False)
    check(False, False)
    assert not user.calls and not user.accounts.calls


def test_interrupted_file_replace_cannot_partially_enable_billing(user, monkeypatch):
    cfg = save(user).json()
    before = user.paths.env.read_bytes()

    def fail_replace(*args):
        raise OSError("failed write")

    with monkeypatch.context() as patch:
        patch.setattr("app.core.config.os.replace", fail_replace)
        change(user, cfg, True, 500)
    assert user.paths.env.read_bytes() == before and not list(user.paths.env.parent.glob(".env.*"))
    assert call(user, "settings") == cfg
    assert not user.calls and not user.accounts.calls


def test_concurrent_edit_of_same_revision_cannot_overwrite_other_decision(user):
    cfg = user.state.config
    rev = cfg.read().public.revision

    def change_fee():
        return cfg.set_metered(SetMetered(enabled=True, revision=rev, confirm=True))

    def change_api():
        return cfg.update(
            SaveAPI(
                base_url="https://example.invalid/v1",
                model="example",
                api_key="temporary",
                enabled=True,
                revision=rev,
            )
        )

    with ThreadPoolExecutor(max_workers=2) as workers:
        results = [workers.submit(fn) for fn in (change_fee, change_api)]
        faults = [job.exception() for job in results if job.exception()]
    assert len(faults) == 1 and isinstance(faults[0], AppError) and faults[0].status == 409
    state = cfg.read().public
    assert state.metered_allowed != state.enabled
    assert not user.calls


@pytest.mark.parametrize("provider", ["api", "deepseek"])
def test_allowance_never_spends_and_each_send_requires_fresh_consent(user, provider):
    cfg = save(user).json()
    assert not preview(user, provider)["can_confirm"]
    change(user, cfg, True)
    job = preview(user, provider)
    assert job["can_confirm"] and not user.calls
    assert confirm(user, job).status_code == 403
    assert confirm(user, job, accept_metered=1).status_code == 422
    assert not user.calls and not user.accounts.calls
    assert confirm(user, job, accept_metered=True).status_code == 202
    assert wait_result(user, job)["state"] == "done"
    assert confirm(user, job, accept_metered=True).status_code == 409
    assert confirm(user, preview(user, provider)).status_code == 403
    assert len(user.calls) == 1 and user.calls[0].provider == provider


@pytest.mark.parametrize("provider", ["api", "deepseek"])
@pytest.mark.parametrize("queued", [True, False])
def test_withdrawal_and_reenable_retire_earlier_send(user, monkeypatch, provider, queued):
    cfg = change(user, save(user).json(), True)
    queue = []
    monkeypatch.setattr(user.state.agent.pool, "submit", lambda fn, *args: queue.append((fn, args)))
    job = preview(user, provider)
    if queued:
        assert confirm(user, job, accept_metered=True).status_code == 202
    off = change(user, cfg, False)
    active = change(user, off, True)
    assert active["revision"] != cfg["revision"]
    if queued:
        fn, args = queue.pop()
        fn(*args)
    assert confirm(user, job, accept_metered=True).status_code == 409
    old = call(user, "jobs/" + job["id"])
    assert old["local"] == job["local"] and not old["can_confirm"]
    assert old["error"]["code"] == ("changed" if queued else "stale_preview")
    assert not queue and not user.calls and not user.accounts.calls


@pytest.mark.parametrize("provider", ["api", "deepseek"])
def test_no_skill_dispatch_from_an_earlier_metered_preview(user, provider):
    cfg = change(user, save(user).json(), True)
    model(user, provider)
    intent = enable(user)
    plan = call(user, BASE + "preview", "POST", **intent)
    assert plan["metered"] and plan["provider"] == provider
    data = dict(**intent, id=plan["id"], confirm=True, public_only=True)
    call(user, BASE + "confirm", "POST", 403, accept_metered=False, **data)
    change(user, change(user, cfg, False), True)
    call(user, BASE + "confirm", "POST", 409, accept_metered=True, **data)
    assert not user.calls and not user.accounts.calls
