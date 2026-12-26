"""Isolated checks for consent, replay, dispatch order and reference freshness."""

import json
import threading
import time
from types import SimpleNamespace
from uuid import uuid4

import pytest
from conftest import FakeAccounts, open_client, sign_in
from library_support import call, consent, project, upload
from sqlalchemy import delete, select, update

from app.core.config import Paths
from app.main import create_app
from app.models.ask_review import AskReview
from app.models.tables import BrowserSession
from app.repositories.owned import writing
from app.services import ask_signal as signal
from app.tools.accounts import check_dispatch
from app.tools.companion_flash import AskFlash

ROUTE = "library/ask/review"
Q = "桃叶工坊周日几点开门？"
DOC = "桃叶工坊周日早上八点开门。"
OTHER = "桃叶工坊周日早上九点开门。"
OK = '{"status":"evidence","ids":[1]}'


def prepare(t, fn, bodies=(DOC,)):
    entries = [upload(t, f"短文{i}.md", body)["entry"] for i, body in enumerate(bodies)]
    t.state.ask_selector = fn
    t.state.ask_allowlist = frozenset({signal.binding(Q, bodies)})
    return entries


def preview(t, q=Q, **kw):
    return call(t, ROUTE + "/preview", "POST", q=q, **kw)


def confirmed(p):
    return {k: p[k] for k in ("q", "project_id", "anchor", "binding")} | dict(
        request_id=uuid4().hex, confirm=True
    )


def send(t, d, code=202):
    return call(t, ROUTE, "POST", code, **d)


def poll(t, d, code=200):
    for _ in range(200):
        x = call(
            t,
            ROUTE + "/" + d["request_id"] + "/result",
            "POST",
            code,
            q=d["q"],
            project_id=d["project_id"],
        )
        if code != 200 or x["status"] != "pending":
            return x
        time.sleep(0.01)
    pytest.fail("not finished")


def test_review_disabled_without_exact_approval(user):
    upload(user, "正文.md", DOC)
    p = preview(user)
    assert not p["eligible"] and p["binding"] == signal.binding(Q, (DOC,))
    assert p["payload"] == signal.payload(Q, (DOC,)) and p["answer"]["status"] == "partial"
    d = confirmed(p)
    send(user, d, 403)
    for patch in [{"q": Q + "？"}, {"anchor": "0" * 64}, {"binding": "0" * 64}]:
        send(user, d | patch, 409)
    for patch in [
        {"confirm": False},
        {"confirm": 1},
        {"instructions": "另选"},
        {"ids": [1]},
        {"owner": "别人"},
        {"selector": "flash"},
    ]:
        send(user, d | patch, 422)
    assert not preview(user, "本周出行有哪些安排？")["eligible"]
    assert user.calls == []


def test_empty_local_only(user):
    p = preview(user)
    assert (
        not p["eligible"] and p["binding"] is None and p["payload"] is None and not p["answer"]["items"]
    )
    send(user, confirmed(p), 422)


@pytest.mark.parametrize(
    "s", ["https://example.org", "x@y.test", "file:///a", "\u200b", "a\x00b", "", "a" * 321]
)
def test_bounded_private(s):
    with pytest.raises(ValueError):
        signal.payload(Q, (s,))
    with pytest.raises(ValueError):
        signal.payload(s, (DOC,))


@pytest.mark.parametrize(
    "raw",
    [
        '{"status":"empty","ids":[1]}',
        '{"status":"conflict","ids":[1]}',
        '{"status":"evidence","ids":[]}',
        '{"status":"partial","ids":[2]}',
        '{"status":"evidence","ids":[true]}',
        '{"status":"evidence","ids":[1.0]}',
        '{"status":"evidence","ids":[0]}',
        '{"status":"evidence","ids":[1,1]}',
        '{"status":"empty","ids":[],"ids":[]}',
        '{"status":"unknown","ids":[]}',
        '{"status":"empty","ids":[],"answer":"猜测"}',
        None,
        "",
        "x" * 181,
        "[]",
    ],
)
def test_reject_model_fields(raw):
    with pytest.raises(ValueError):
        signal.parse(raw, 1)


@pytest.mark.parametrize(
    "status,indices", [("conflict", [1, 2]), ("partial", [1]), ("empty", []), ("evidence", [2])]
)
def test_only_selected_current_originals_are_shown_once(user, status, indices):
    calls = []

    def selector(prompt, raw):
        calls.append((prompt, raw))
        return json.dumps(dict(status=status, ids=indices))

    prepare(user, selector, (DOC, OTHER))
    p = preview(user)
    assert p["eligible"] and not calls
    d = confirmed(p)
    assert send(user, d)["status"] == "pending"
    r = poll(user, d)
    assert r["status"] == "done" and r["answer"]["status"] == status
    refs = r["answer"]["items"]
    assert refs == [p["answer"]["items"][i - 1] for i in indices]
    for ref in refs:
        assert call(user, "library/ask/reference", "POST", **ref)["body"] == ref["quote"]
    assert send(user, d) == r
    send(user, d | dict(request_id=uuid4().hex), 409)
    poll(user, d | dict(q="问错了"), 409)
    assert calls == [(signal.SYSTEM, p["payload"])]
    with user.state.db() as db:
        row = db.scalar(select(AskReview))
        assert DOC not in str(vars(row)) and Q not in str(vars(row))
    with writing(user.state.db) as db:
        db.execute(update(AskReview).values(indices="9"))
    poll(user, d, 409)


def test_binding_not_reused_by_switching_project(user):
    calls = []
    e = prepare(user, lambda *_: calls.append(1) or OK)[0]
    p = project(user)
    call(user, "library/" + e["id"] + "/project", "PUT", **consent(e), project_id=p["id"], linked=True)
    d = confirmed(preview(user))
    send(user, d)
    assert poll(user, d)["status"] == "done"
    other = preview(user, project_id=p["id"])
    assert other["anchor"] != d["anchor"] and other["binding"] == d["binding"]
    send(user, confirmed(other), 409)
    assert calls == [1]


@pytest.mark.parametrize("change", ["logout", "edit", "cancel", "revoke", "selector"])
def test_dispatch_guard_rechecks_before_final_send(user, change):
    start, go, done = threading.Event(), threading.Event(), threading.Event()
    sent = []

    def delayed(*_):
        start.set()
        try:
            assert go.wait(5)
            check_dispatch()
            sent.append(1)
            return OK
        finally:
            done.set()

    e = prepare(user, delayed)[0]
    d = confirmed(preview(user))
    try:
        send(user, d)
        assert start.wait(4)
        assert send(user, d)["status"] == "pending"
        if change == "cancel":
            assert (
                call(user, ROUTE + "/" + d["request_id"], "DELETE", confirm=True)["status"]
                == "cancelled"
            )
        elif change == "edit":
            call(user, "library/" + e["id"], "PATCH", **consent(e), body="内容已经修订。")
        elif change == "logout":
            with writing(user.state.db) as db:
                db.execute(delete(BrowserSession))
        elif change == "revoke":
            user.state.ask_allowlist = frozenset()
        else:
            user.state.ask_selector = None
    finally:
        go.set()
    assert done.wait(5)
    if change == "logout":
        sign_in(user.client)
    if change == "edit":
        poll(user, d, 409)
    else:
        assert poll(user, d)["status"] == ("cancelled" if change == "cancel" else "unavailable")
    assert not sent


@pytest.mark.parametrize("error", [RuntimeError, TimeoutError, ValueError, None])
def test_model_failure_returns_unverified_material(user, error):
    calls = []

    def selector(*_):
        calls.append(1)
        if error:
            raise error("private")
        return '{"status":"conflict","ids":[5]}'

    prepare(user, selector)
    d = confirmed(preview(user))
    send(user, d)
    r = poll(user, d)
    assert r["status"] == "unavailable" and "private" not in str(r)
    assert r["answer"]["status"] == "partial" and r["answer"]["items"][0]["quote"] == DOC
    assert send(user, d) == r and calls == [1]


def test_cap_and_queue_failure(user, monkeypatch):
    prepare(user, lambda *_: pytest.fail("unexpected call"))
    d = confirmed(preview(user))
    with user.state.ask_capacity, user.state.ask_capacity:
        send(user, d, 429)

    def fail(*args):
        raise RuntimeError()

    monkeypatch.setattr(user.state.ask_workers, "submit", fail)
    send(user, d, 503)
    assert poll(user, d)["status"] == "unavailable"


@pytest.mark.parametrize("interrupt", [True, False])
def test_actual_reopen_after_restart(tmp_path, interrupt, monkeypatch):
    calls = []

    def open_one():
        return open_client(
            create_app(
                Paths(tmp_path / "db", tmp_path / ".env"),
                accounts=FakeAccounts(),
                ask_selector=lambda *_: calls.append(1) or OK,
                ask_allowlist=frozenset({signal.binding(Q, (DOC,))}),
            )
        )

    with open_one() as c:
        sign_in(c)
        t = SimpleNamespace(client=c)
        upload(t, "原件.md", DOC)
        d = confirmed(preview(t))
        if interrupt:
            monkeypatch.setattr(c.app.state.ask_workers, "submit", lambda *_: None)
        send(t, d)
        if not interrupt:
            assert poll(t, d)["status"] == "done"
    with open_one() as c:
        sign_in(c)
        t = SimpleNamespace(client=c)
        r = poll(t, d)
        assert r["status"] == ("unavailable" if interrupt else "done")
        assert send(t, d) == r and len(calls) == int(not interrupt)


def test_transport_only_allows_exact_payload(monkeypatch):
    transport = AskFlash()

    def no_client(*args):
        pytest.fail("unexpected client")

    monkeypatch.setattr("app.tools.companion_flash._verified_client", no_client)
    valid = signal.payload(Q, (DOC,))
    for raw in ("{}", "[]", " " + valid, valid.replace('"编号":1', '"编号":2')):
        with pytest.raises(RuntimeError):
            transport(signal.SYSTEM, raw)
    with pytest.raises(RuntimeError):
        transport("unapproved", valid)
    assert not transport.records
