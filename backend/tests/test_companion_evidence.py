"""Isolated HTTP tests. Exercise durable claims and revocation at the provider boundary."""

from types import SimpleNamespace
from uuid import uuid4

import pytest
from conftest import FakeAccounts, open_client, sign_in
from library_support import call, consent
from sqlalchemy import delete, select
from test_companion import BODY, QUESTION, QUOTE, begin, draft, path, positions, show, submit
from test_research_replay import offline

from app.api.routes import logged_in
from app.core.config import Paths
from app.main import create_app
from app.models.companion import ReadingEvidence
from app.models.tables import BrowserSession
from app.repositories.owned import writing
from app.services import companion_routing as routing
from app.tools.accounts import check_dispatch

LINES = ["西门。", QUOTE, "四人去剧场。", "没有晴天样本，无法确认天气影响。"]
SAMPLE = dict(question=QUESTION, selection=2, sentences=LINES)
DIGEST = routing.binding(SAMPLE)
F = '{"mode":"related","refs":[3]}'
G = '{"mode":"related","roles":["other","fact","fact","other"]}'


def setup_case(t):
    _, _, pin = positions(t)
    row = begin(t, pin)
    url = path(row) + "/evidence"
    data = dict(**consent(row), binding=DIGEST, request_id=uuid4().hex)
    return row, url, data


def enable(t, selector):
    t.state.companion_selector = selector
    t.state.companion_allowlist = frozenset([DIGEST])


def test_no_implicit_activation_or_client_control(user):
    row, url, data = setup_case(user)
    preview = call(user, url + "/preview", "POST", **consent(row))
    assert not preview["eligible"] and preview["binding"] == DIGEST
    assert all(preview[k] == v for k, v in SAMPLE.items())
    call(user, url, "POST", 403, **data)
    user.state.companion_selector = lambda *_: pytest.fail("unexpected provider call")
    call(user, url, "POST", 403, **data)
    user.state.companion_allowlist = frozenset([DIGEST])
    for override in (
        dict(confirm=False),
        dict(confirm=1),
        dict(provider="flash"),
        dict(binding=""),
        dict(question=QUESTION),
        dict(sentences=LINES),
    ):
        call(user, url, "POST", 422, **(data | override))
    call(user, url, "POST", 409, **(data | dict(binding="0" * 64)))
    hooks = user.client.app.dependency_overrides
    hooks[logged_in] = lambda: "other"
    try:
        call(user, url, "POST", 404, **data)
        call(user, url + "/preview", "POST", 404, **consent(row))
    finally:
        hooks.clear()
    assert not user.calls and not user.accounts.calls
    submit(user, row)
    call(user, url, "POST", 409, **data)


def test_dispatch_claim_survives_restart_and_new_request_id_cannot_reissue(tmp_path, paths):
    attempts = []

    def dispatch(arm, system, body):
        assert body == routing.dump(routing.envelope(SAMPLE))
        assert system == routing.SYSTEM[arm]
        attempts.append(arm)
        return F if arm == "F" else G

    box = Paths(tmp_path / "isolated", tmp_path / "isolated.env")
    app = create_app(
        box,
        accounts=FakeAccounts(),
        companion_selector=dispatch,
        companion_allowlist=frozenset([DIGEST]),
    )
    with open_client(app) as client:
        sign_in(client)
        t = SimpleNamespace(client=client)
        row, url, data = setup_case(t)
        assert call(t, url + "/preview", "POST", **consent(row))["eligible"]
        prior = show(t, row)
        item = call(t, url, "POST", **data)
        assert item["mode"] == "related" and item["refs"] == [2, 3]
        assert [c["quote"] for c in item["citations"]] == LINES[1:3]
        first = item["citations"][0]
        assert first["start"] == BODY.rindex(QUOTE) == first["utf16_start"] - 1
        assert prior == show(t, row)
        assert call(t, url, "POST", **data) == item
        call(t, url, "POST", 409, **(data | dict(request_id=uuid4().hex)))
        assert attempts == ["F", "G"]
        with app.state.db() as db:
            stored = db.scalar(select(ReadingEvidence))
            assert QUESTION not in stored.result and QUOTE not in stored.result
    with offline(box) as t:
        cached = url + "/" + data["request_id"]
        assert call(t, cached, version=row["version"]) == item
        assert call(t, url, "POST", **data) == item
        call(t, path(row), "DELETE", **consent(row))
        call(t, cached, status=404, version=row["version"])
        with t.client.app.state.db() as db:
            assert not db.scalar(select(ReadingEvidence))


@pytest.mark.parametrize("fault", ["logout", "changed", "revoked", "during_setup", "after_g"])
def test_revocation_before_and_after_each_step(user, fault):
    row, url, data = setup_case(user)
    arms = []

    def run(arm, *_):
        if fault == "during_setup":
            user.state.companion_allowlist = frozenset()
        check_dispatch()
        arms.append(arm)
        if fault == "logout":
            with writing(user.state.db) as db:
                db.execute(delete(BrowserSession))
        if fault == "changed":
            draft(user, row, "草稿改了。")
        if fault == "revoked" or (fault == "after_g" and arm == "G"):
            user.state.companion_selector = None
        return F if arm == "F" else G

    enable(user, run)
    status = {"logout": 401, "changed": 409}.get(fault, 403)
    call(user, url, "POST", status, **data)
    assert arms == {"during_setup": [], "after_g": ["F", "G"]}.get(fault, ["F"])
    with user.state.db() as db:
        assert db.scalar(select(ReadingEvidence)).result is None
    if fault == "logout":
        sign_in(user.client)
    enable(user, lambda *_: pytest.fail("pending retry"))
    call(user, url, "POST", 409, **data)
    call(user, url + "/" + data["request_id"], status=409, version=row["version"])


@pytest.mark.parametrize("bad", ["timeout", "invented", "extra_answer", "bad_g"])
def test_never_emit_untrusted_prose_or_retry(user, bad):
    _, url, data = setup_case(user)
    arms = []

    def selector(arm, *_):
        arms.append(arm)
        if bad == "timeout":
            raise TimeoutError("untrusted prose")
        if bad == "invented":
            return '{"mode":"direct","refs":[7]}'
        if bad == "extra_answer":
            return '{"mode":"direct","refs":[1],"answer":"untrusted prose"}'
        return F if arm == "F" else '{"mode":"related","roles":["fact"]}'

    enable(user, selector)
    item = call(user, url, "POST", **data)
    assert item["mode"] == "unavailable" and not item["citations"] and not item["refs"]
    assert "untrusted" not in str(item)
    assert call(user, url, "POST", **data) == item
    assert arms == (["F", "G"] if bad == "bad_g" else ["F"])
    with writing(user.state.db) as db:
        db.scalar(select(ReadingEvidence)).result = '{"mode":"direct","refs":[1]}'
    call(user, url, "POST", 409, **data)


def test_durable_exclusion_while_provider_running(user):
    _, url, data = setup_case(user)

    def selector(*_):
        call(user, url, "POST", 409, **data)
        call(user, url, "POST", 409, **(data | dict(request_id=uuid4().hex)))
        return '{"mode":"direct","refs":[3]}'

    enable(user, selector)
    assert call(user, url, "POST", **data)["refs"] == [3]


@pytest.mark.parametrize("suffix", ["又一句。" * 5, "甲" * 321, "乙" * 220 + "。" + "丙" * 220 + "。"])
def test_no_truncation_or_broadening(user, suffix):
    _, pin, _ = positions(user, QUOTE + suffix + "\n" + QUOTE)
    for scope in ("paragraph", "article", "source", "selection"):
        row = begin(user, pin, scope=scope)
        call(user, path(row) + "/evidence/preview", "POST", 422, **consent(row))
