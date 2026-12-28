"""Exercise saved preferences against real routes, with all model/OCR effects replaced."""

import json
from types import SimpleNamespace

import pytest
from conftest import confirm, preview, sign_in, wait_result
from conftest import save as configure
from library_support import call
from sqlalchemy import select
from test_ask_review import confirmed, send
from test_ask_review import prepare as review_sample
from test_ask_review import preview as review_intent
from test_authoring_runtime import (
    BASE,
    BRIEF,
    DRAFT,
    enable,
    model,
    prepare,
    settle,
)
from test_authoring_runtime import confirm as submit_author
from test_figure_text import CONFIRM, IMAGE, output
from test_library_ask import A, B, add, ask
from test_reading import attach, save
from test_reading import prepare as pin_source
from test_reading_png import encode

from app.models.skill_authoring import Authoring
from app.repositories.owned import writing
from app.services import ask_candidates, model_choices, skill_authoring
from app.tools import figure_text, providers
from app.tools.accounts import check_dispatch


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.setattr(model_choices, "ocr_available", lambda: False)
    for effect in ("chatgpt", "deepseek", "compatible", "executable", "probe", "api_address"):
        monkeypatch.setattr(providers, effect, lambda *_a, **_k: pytest.fail("unmocked transport"))


def test_summary_uses_the_saved_provider_at_preview_and_rechecks_on_confirmation(user):
    chosen = model(user)
    for forged in (True, 0, 1.5):
        call(user, "jobs", "POST", 422, provider="chatgpt", preference_version=forged)
    call(user, "jobs", "POST", 409, provider="api", preference_version=chosen["version"])
    earlier = preview(user, preference_version=chosen["version"])
    model(user, "local")
    assert not call(user, "jobs/" + earlier["id"])["can_confirm"]
    assert confirm(user, earlier).status_code == 409 and not user.calls
    selected = model(user)
    job = preview(user, preference_version=selected["version"])
    assert job["can_confirm"] and not user.calls
    assert confirm(user, job).status_code == 202
    assert wait_result(user, job)["state"] == "done"
    assert [(j.provider, j.model) for j in user.calls] == [("chatgpt", "sample-model")]


def test_summary_rejects_change_during_transport_setup(user):
    selected = model(user)
    job = preview(user, preference_version=selected["version"])

    def suspended(*args):
        model(user, "local")
        check_dispatch()
        pytest.fail("stale transfer")

    user.state.agent.generate = suspended
    assert confirm(user, job).status_code == 202
    result = wait_result(user, job)
    assert result["state"] == "fallback" and result["error"]["code"] == "changed"


def test_selected_local_retrieval_and_ranking_run_without_external_effects(user, monkeypatch):
    add(user, A, B)
    before = ask(user)
    assert len(before["items"]) == 2
    model(user, "local", "retrieval")
    model(user, "local", "rerank")
    calls = []
    rank = ask_candidates.rank_locally

    def compare(q, result):
        calls.append("rank")
        return rank(q, result)

    monkeypatch.setattr(ask_candidates, "rank_locally", compare)
    current = ask(user)
    assert calls == ["rank"]
    assert sorted(t["quote"] for t in current["items"]) == sorted(t["quote"] for t in before["items"])
    supplemental = ask_candidates.expand

    def second_pass(*args):
        calls.append("supplement")
        return supplemental(*args)

    monkeypatch.setattr(ask_candidates, "expand", second_pass)
    ask(user, "没有记录的虚构星球参观时间是什么？")
    assert "supplement" in calls
    assert not user.calls and not user.accounts.calls


def test_local_choice_vetoes_external_review_even_on_a_preapproved_sample(user):
    review_sample(user, lambda *_: pytest.fail("no model"))
    initial = review_intent(user)
    assert initial["eligible"]
    model(user, "local", "rerank")
    updated = review_intent(user)
    assert not updated["eligible"]
    send(user, confirmed(initial), 409)
    send(user, confirmed(updated), 403)
    assert not user.calls


def test_local_image_preference_skips_ocr_and_on_device_choice_is_bound(user, monkeypatch):
    trace = []
    pin = save(user, pin_source(user))
    path = attach(user, pin, content=encode(IMAGE)) + "/text"
    monkeypatch.setattr(figure_text, "recognize", lambda b: trace.append(b) or output())
    model(user, "local", "vision")
    assert "原图回查" in call(user, path, "POST", **CONFIRM)["message"] and not trace
    monkeypatch.setattr(model_choices, "ocr_available", lambda: True)
    model(user, "ocr", "vision")
    assert call(user, path, "POST", **CONFIRM)["status"] == "recognized" and trace == [IMAGE]

    def change(_):
        model(user, "local", "vision")
        return output()

    monkeypatch.setattr(figure_text, "recognize", change)
    call(user, path, "POST", 409, **CONFIRM)
    assert not user.calls and not user.accounts.calls


@pytest.mark.parametrize("provider", ["api", "deepseek", "chatgpt"])
def test_skill_model_path_hits_only_the_selected_transport(user, monkeypatch, provider):
    # Exercise the real dispatcher and replace only its last connector, never any credentials.
    if provider != "chatgpt":
        monkeypatch.setenv("SHIZHI_ALLOW_METERED", "true")
        with user.paths.env.open("a") as env:
            env.write("\nSHIZHI_ALLOW_METERED=true\n")
    if provider == "api":
        assert configure(user).status_code == 200
    data = enable(user)
    model(user, provider)
    assert call(user, "settings/skills")["model_authoring"]["state"] == "ready"
    p = call(user, BASE + "preview", "POST", **data)
    assert p["metered"] == (provider != "chatgpt")
    request = data | dict(id=p["id"])
    if p["metered"]:
        submit_author(user, request, 403)
    calls = []

    def stub(job, cfg, usage, **options):
        check_dispatch()
        assert options["instruction"] == skill_authoring.SYSTEM
        if provider == "chatgpt":
            assert not options["output_schema"]["additionalProperties"]
        calls.append((job.provider, job.model, [m.text for m in job.materials]))
        return providers.Reply(json.dumps(DRAFT), usage)

    async def compatible(*args, **kw):
        return stub(*args, **kw)

    if provider == "api":
        monkeypatch.setattr(providers, "compatible", compatible)
    else:
        monkeypatch.setattr(providers, provider, stub)
    user.state.agent.generate = providers.generate
    submit_author(user, request, accept_metered=p["metered"])
    result = settle(user, request)
    assert result["status"] == "done" and result["proposal"]["draft"]["name"] == DRAFT["name"]
    assert calls == [(provider, p["model"], [p["title"], BRIEF])]
    with user.state.db() as db:
        row = db.get(Authoring, p["id"])
        assert row.status == "delivered"
        assert BRIEF not in str(vars(row)) and DRAFT["name"] not in str(vars(row))


def test_open_authorizations_are_invalidated_after_restart_and_never_resent(paths):
    from conftest import FakeAccounts, open_client

    from app.main import create_app

    def app():
        return create_app(
            paths, accounts=FakeAccounts(), generate=lambda *_: pytest.fail("no dispatch")
        )

    with open_client(app()) as c:
        sign_in(c)
        user = SimpleNamespace(client=c, state=c.app.state, calls=[], accounts=c.app.state.accounts)
        data = prepare(user)
        with writing(user.state.db) as db:
            row = db.get(Authoring, data["id"])
            row.status = "pending"
        before = dict(c.cookies)
    with open_client(app()) as c:
        c.cookies.update(before)
        user = SimpleNamespace(client=c, state=c.app.state)
        assert call(user, BASE + "result", "POST", **data)["status"] == "failed"
        submit_author(user, data, 409)
        with user.state.db() as db:
            assert db.scalars(select(Authoring.status)).all() == ["failed"]
