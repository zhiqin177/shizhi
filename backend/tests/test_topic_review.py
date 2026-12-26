"""Use the public endpoints and a local, bounded model stand-in."""

import threading
import time
from uuid import uuid4

import pytest
from library_support import call, consent
from sqlalchemy import delete, select, update
from test_project_topics import OPEN, TEXT, active, first, link, locate, selected
from test_research_replay import offline

from app.models.library import Origin, ProjectLink
from app.models.tables import BrowserSession
from app.models.topic_review import TopicReview
from app.repositories.owned import writing
from app.services import project_topics, topic_signal
from app.tools.accounts import check_dispatch

BASE = "projects/topics/review"
DOC = "按名字查了五家门店，有两家连所在城市都不对。"
YES = '{"use":true}'
NO = '{"use":false}'


def target(t, body=DOC, p=None):
    p = p or active(t)
    e = link(t, p, body, uuid4().hex + ".md")
    return (
        p,
        e,
        dict(
            project_id=p["id"],
            project_version=p["version"],
            entry_id=e["id"],
            entry_version=e["version"],
        ),
    )


def preview(t, ref):
    return call(t, BASE + "/preview", "POST", **ref)


def confirmed(t, ref):
    r = preview(t, ref)
    return {
        **ref,
        "request_id": uuid4().hex,
        "binding": r["binding"],
        "anchor": r["anchor"],
        "confirm": True,
    }


def enable(t, fn, *bodies):
    t.state.topic_selector = fn
    t.state.topic_allowlist = frozenset(topic_signal.binding(b) for b in bodies or (DOC,))


def submit(t, d, status=202):
    return call(t, BASE, "POST", status, **d)


def poll(t, d):
    for _ in range(250):
        r = call(t, BASE + "/" + d["request_id"])
        if r["status"] != "pending":
            return r["status"]
        time.sleep(0.01)
    pytest.fail("no terminal result")


def cancel(t, d):
    return call(t, BASE + "/" + d["request_id"], "DELETE", confirm=True)["status"]


def test_no_send_by_preview_listing_or_forged_fields(user):
    p, _, ref = target(user)
    a = preview(user, ref)
    assert not a["eligible"] and a["report"] == DOC and a["instructions"] == topic_signal.SYSTEM
    d = confirmed(user, ref)
    submit(user, d, 403)
    enable(user, lambda *_: pytest.fail("unexpected dispatch"))
    assert preview(user, ref)["eligible"]
    for patch in (
        {"confirm": 1},
        {"confirm": False},
        {"use": True},
        {"report": DOC},
        {"status": "accepted"},
        {"owner_id": "b"},
    ):
        response = user.client.post("/api/v1/" + BASE, json=d | patch)
        assert response.status_code == 422
        assert set(response.json()["error"]) == {"code", "message"}
    for patch in (
        {"binding": "0" * 64},
        {"anchor": "a" * 64},
        {"project_version": 123},
        {"entry_version": 123},
    ):
        submit(user, d | patch, 409)
    assert not first(selected(user, p))
    assert not user.accounts.calls


@pytest.mark.parametrize(
    "reply,outcome",
    [
        (YES, "accepted"),
        (NO, "rejected"),
        ("bad", "unavailable"),
        ('{"use":true,"text":"x"}', "unavailable"),
        (None, "unavailable"),
    ],
)
def test_exact_request_idempotent_reopen_and_fail_closed(user, reply, outcome):
    calls = []

    def model(s, b):
        check_dispatch()
        calls.append((s, b))
        if reply is None:
            raise TimeoutError
        return reply

    enable(user, model, TEXT)
    p, _, ref = target(user, TEXT)
    assert first(selected(user, p))
    d = confirmed(user, ref)
    submit(user, d)
    assert poll(user, d) == outcome
    assert submit(user, d)["status"] == outcome
    submit(user, d | {"request_id": uuid4().hex}, 409)
    assert calls == [(topic_signal.SYSTEM, topic_signal.payload(TEXT))]
    plan = selected(user, p)
    if outcome == "accepted":
        pos = locate(plan)
        assert call(user, OPEN, "POST", **pos)["quote"] == TEXT
        assert cancel(user, d) == "cancelled"
        call(user, OPEN, "POST", 409, **pos)
    assert not first(selected(user, p))
    assert len(calls) == 1


@pytest.mark.parametrize("change", ["cancel", "revoke", "unlink", "edit", "disconnect", "session"])
def test_late_positive_is_never_published(user, change):
    started, gate = threading.Event(), threading.Event()

    def model(*_):
        started.set()
        assert gate.wait(8)
        return YES

    enable(user, model)
    p, e, ref = target(user)
    d = confirmed(user, ref)
    route = "library/" + e["id"]
    try:
        submit(user, d)
        assert started.wait(5)
        assert submit(user, d)["status"] == "pending"
        assert not first(selected(user, p))
        if change == "cancel":
            cancel(user, d)
        if change == "revoke":
            user.state.topic_allowlist = frozenset()
        if change == "unlink":
            call(user, route + "/project", "PUT", **consent(e), linked=False, project_id=p["id"])
        if change == "edit":
            call(user, route, "PATCH", **consent(e), body="已更新的本地报告内容。")
        if change == "disconnect":
            user.state.topic_selector = None
        if change == "session":
            with writing(user.state.db) as db:
                db.execute(delete(BrowserSession))
    finally:
        gate.set()
    for _ in range(250):
        with user.state.db() as db:
            status = db.scalar(select(TopicReview.status))
        if status != "pending":
            break
        time.sleep(0.01)
    assert status == ("cancelled" if change == "cancel" else "unavailable")


def test_same_name_unlinked_origin_or_moved_pointer_forbidden(user):
    enable(user, lambda *_: YES)
    p, e, ref = target(user)
    other = active(user)
    d = confirmed(user, ref)
    submit(user, d)
    assert poll(user, d) == "accepted"
    chosen = selected(user, p)
    pos = locate(chosen)
    assert first(chosen)[0]["quote"] == DOC
    call(user, OPEN, "POST", 409, **(pos | {"start": 1}))
    call(user, OPEN, "POST", 409, **(pos | {"project_id": other["id"]}))
    with writing(user.state.db) as db:
        db.execute(delete(Origin).where(Origin.entry_id == e["id"]))
    call(user, OPEN, "POST", 409, **pos)
    call(user, BASE + "/" + d["request_id"], "GET", 409)
    assert not first(selected(user, p))


def test_link_substitution_rejects_old_consent(user):
    enable(user, lambda *_: YES)
    p, e, ref = target(user)
    d = confirmed(user, ref)
    with writing(user.state.db) as db:
        db.execute(update(ProjectLink).where(ProjectLink.entry_id == e["id"]).values(id=uuid4().hex))
    submit(user, d, 409)
    assert confirmed(user, ref)["anchor"] != d["anchor"]


def test_review_is_not_swapped_during_page_generation(user, monkeypatch):
    enable(user, lambda *_: YES)
    p, _, ref = target(user)
    d = confirmed(user, ref)
    submit(user, d)
    assert poll(user, d) == "accepted"
    orig = project_topics._build

    def change(*args):
        page = orig(*args)
        cancel(user, d)
        return page

    monkeypatch.setattr(project_topics, "_build", change)
    call(user, "projects/topics", "POST", 409, project_id=p["id"])


def test_decision_integrity_and_restart(paths):
    with offline(paths) as t:
        t.state = t.client.app.state
        enable(t, lambda *_: YES)
        p, _, ref = target(t)
        d = confirmed(t, ref)
        submit(t, d)
        assert poll(t, d) == "accepted"
    with offline(paths) as t:
        assert poll(t, d) == "accepted"
        assert first(selected(t, p))[0]["quote"] == DOC
        with writing(t.client.app.state.db) as db:
            db.execute(update(TopicReview).values(fingerprint="a" * 64))
        assert not first(selected(t, p))
        call(t, BASE + "/" + d["request_id"], "GET", 409)


def test_multiple_reports_and_independent_decisions(user):
    docs = [f"第{i}份报告。" + DOC for i in range(6)]
    enable(user, lambda s, b: NO if docs[0] in b else YES, *docs)
    p = active(user)
    for i, body in enumerate(docs):
        _, _, ref = target(user, body, p)
        d = confirmed(user, ref)
        submit(user, d)
        assert poll(user, d) == ("accepted" if i else "rejected")
    topic = selected(user, p)["topics"][0]
    assert topic["more_possible"] and len(topic["materials"]) == 4
    assert {m["quote"] for m in topic["materials"]} == set(docs[2:])


def test_interrupted_claim_never_restarts_dispatch(paths, monkeypatch):
    with offline(paths) as t:
        t.state = t.client.app.state
        enable(t, lambda *_: pytest.fail("task should not start"))
        p, _, ref = target(t)
        d = confirmed(t, ref)
        monkeypatch.setattr(t.state.topic_workers, "submit", lambda *_: None)
        assert submit(t, d)["status"] == "pending"
    with offline(paths) as t:
        t.state = t.client.app.state
        enable(t, lambda *_: pytest.fail("must not resend"))
        assert submit(t, d)["status"] == "unavailable"
        assert poll(t, d) == "unavailable"
        assert not first(selected(t, p))


def test_unconfirmed_and_unrelated_reports_cannot_piggyback(user):
    p = active(user)
    link(user, p, TEXT, "未核对.md")
    enable(user, lambda *_: YES)
    _, _, ref = target(user, DOC, p)
    d = confirmed(user, ref)
    submit(user, d)
    assert poll(user, d) == "accepted"
    assert [i["quote"] for i in first(selected(user, p))] == [DOC]
    p2 = active(user)
    link(user, p2, TEXT + "另一项目。", "旧版项目.md")
    assert first(selected(user, p2))
    submit(user, d | {"project_id": p2["id"]}, 409)


def test_capacity_keeps_unsent_request_available(user):
    gate = threading.Event()

    def model(*_):
        assert gate.wait(10)
        return NO

    docs = [DOC + str(n) for n in range(3)]
    enable(user, model, *docs)
    items = [confirmed(user, target(user, s)[-1]) for s in docs]
    try:
        submit(user, items[0])
        submit(user, items[1])
        submit(user, items[2], 429)
    finally:
        gate.set()
    for d in items[:2]:
        assert poll(user, d) == "rejected"
    submit(user, items[2])
    assert poll(user, items[2]) == "rejected"


def test_last_review_deleted_does_not_restore_unchecked_keyword_hit(paths):
    with offline(paths) as t:
        t.state = t.client.app.state
        enable(t, lambda *_: YES)
        project = active(t)
        link(t, project, TEXT, "未核对的检索报告.md")
        _, entry, ref = target(t, DOC, project)
        d = confirmed(t, ref)
        submit(t, d)
        assert poll(t, d) == "accepted"
        assert [v["quote"] for v in first(selected(t, project))] == [DOC]
        call(t, "library/" + entry["id"], "DELETE", **consent(entry))
        assert not first(selected(t, project))
    with offline(paths) as t:
        assert not first(selected(t, project))


def test_current_tech_version_is_checked_before_top_four(user):
    from library_support import project

    p = project(user, "多版本", stage="原型", next_step="验证检索 v2.1")
    docs = ["检索 v2.1 已测，头两条都是目标。"] + [
        f"检索 v2.0 使用第{i}个名字，首条准确。" for i in range(4)
    ]
    enable(user, lambda *_: YES, *docs)
    for body in docs:
        _, _, ref = target(user, body, p)
        d = confirmed(user, ref)
        submit(user, d)
        assert poll(user, d) == "accepted"
    plan = selected(user, p)
    assert [r["quote"] for r in first(plan)] == docs[:1]
    assert call(user, OPEN, "POST", **locate(plan))["quote"] == docs[0]


def test_revoked_after_open_before_saving_cannot_create_new_pin(user, monkeypatch):
    enable(user, lambda *_: YES)
    p, _, ref = target(user)
    d = confirmed(user, ref)
    submit(user, d)
    assert poll(user, d) == "accepted"
    pos = locate(selected(user, p))
    original = project_topics.reference

    def read_then_cancel(*args):
        answer = original(*args)
        assert cancel(user, d) == "cancelled"
        return answer

    monkeypatch.setattr(project_topics, "reference", read_then_cancel)
    call(user, "reading/pins", "POST", 409, confirm=True, reference=pos)
