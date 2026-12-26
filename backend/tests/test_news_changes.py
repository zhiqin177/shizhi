"""Corrections and withdrawals against actual daily receipts, not mock API responses."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from library_support import call
from sqlalchemy import delete, select, update
from test_research_replay import offline
from test_topic_frontier import NOW, seed

from app.api.routes import logged_in
from app.core.config import OWNER
from app.core.errors import AppError
from app.models.insights import Article, NewsChange
from app.models.library import Origin, Source
from app.models.tables import Audit
from app.schemas.news_changes import NewsDecision
from app.services import home, news_changes
from app.services.phones import snapshot

TOPIC = "弦音-2.1"
EVENT = "latency"


def story(n, role="独立评测", topic="2.1", text=None, host=None, complete=True):
    result = text or f"静室短句延迟为{n}毫秒。"
    tail = "｜局限：仅短句" if complete else ""
    return (
        f"【{role}】弦音 {topic} 延迟实测｜独立记录首字延迟。"
        f"｜任务：转写｜条件：静室｜对照：人工｜结果：{result}{tail}"
        f"｜https://{host or 'lab' + str(n)}.example/{n}"
    )


def submit(t, rows, *, review=True):
    factory = t.client.app.state.db
    seed(factory, rows, OWNER)
    with snapshot(factory) as db:
        cards = {a.url.rsplit("/", 1)[-1]: a for a in db.scalars(select(Article))}
        payloads = [
            dict(
                id=cards[s.rsplit("/", 1)[-1]].id,
                version=cards[s.rsplit("/", 1)[-1]].version,
                topic=cards[s.rsplit("/", 1)[-1]].topic,
                kind=cards[s.rsplit("/", 1)[-1]].kind,
                facts=cards[s.rsplit("/", 1)[-1]].facts,
                confirm=True,
            )
            for s in rows
        ]
    if not review:
        return payloads
    return [call(t, "news/" + r.pop("id") + "/evidence", "PUT", **r) for r in payloads]


def make(card, revision=1, action="publish", record="lab", **opts):
    body = dict(
        event=EVENT,
        topic=TOPIC,
        record=record,
        publisher=record,
        study=record,
        revision=revision,
        action=action,
        role="independent_test",
        confirm=True,
    )
    if card is not None:
        body.update(article_id=card["id"], article_version=card["version"], stance="support")
    return {**body, **opts}


def post(t, body, status=200):
    return call(t, "news/changes", "POST", status, **body)


def page(t, status=200, **data):
    return call(t, "news/timeline", "POST", status, **{"event": EVENT, "topic": TOPIC, **data})


def legacy(t):
    return {e["id"] for g in call(t, "news")["groups"] for e in g["evidence"]}


def test_correction_withdrawal_history_reopen_and_restart(paths):
    with offline(paths) as t:
        a, b, c = submit(t, [story(220), story(330), story(440)])
        first = make(a)
        assert post(t, first)["result"] == "accepted"
        assert post(t, first)["result"] == "duplicate"
        assert page(t)["assessment"] == "supported"
        post(t, make(b, 2, "correct", stance="refute"))
        view = page(t)
        assert view["assessment"] == "refuted" and view["items"][0]["quote"] == b["facts"]["result"]
        assert a["id"] not in legacy(t)
        assert call(t, "news/" + a["id"], status=409)["error"]
        assert {x["status"] for x in page(t, history=True)["items"]} == {"superseded", "current"}
        post(t, make(None, 3, "withdraw"))
        assert post(t, first)["result"] == "late"
    with offline(paths) as t:
        result = page(t)
        assert result["items"][0]["status"] == "withdrawn" and result["items"][0]["quote"] == ""
        assert result["independent_on_page"] == 0 and legacy(t) == {c["id"]}
        with snapshot(t.client.app.state.db) as db:
            assert {r.id for r in home.daily_rows(db, OWNER, NOW)[1]} == {c["id"]}
        assert [x for x in page(t, history=True)["items"] if x["article_id"] == b["id"]][0][
            "status"
        ] == "withdrawn"
        post(t, make(c, 4, "correct"), 409)
        post(t, make(c, 4, "reopen"))
        assert page(t)["items"][0]["article_id"] == c["id"]


def test_rejects_rebinding_and_stale_requests(user):
    a, b = submit(user, [story(1), story(2)])
    post(user, make(a))
    for bad in [
        make(b, 3, "correct"),
        make(b, 2, "publish"),
        make(b, 2, "correct", study="fake"),
        make(b),
        make(a, record="other"),
        make(b, record="bad", topic="弦音-2.2"),
        make(b, record="new", article_version=1),
        make(a, 2, "correct"),
    ]:
        post(user, bad, 409)
    assert page(user, history=True)["total"] == 1
    for bad in (
        {"confirm": 1},
        {"revision": True},
        {"record": "X Y"},
        {"article_version": None},
        {"action": "withdraw"},
        {"quote": "编造"},
        {"role": "announcement"},
    ):
        post(user, make(b, **bad), 422)


@pytest.mark.parametrize("field", ["study", "publisher", "host"])
def test_one_study_counted_once(user, field):
    a, b = submit(user, [story(12), story(13, host="lab12" if field == "host" else None)])
    post(user, make(a))
    opts = {field: "lab"} if field != "host" else {}
    post(user, make(b, record="second", **opts))
    assert page(user)["independent_on_page"] == 1


def test_roles_mixed_evidence_and_paging(user):
    a, b, c, d, e = submit(
        user, [story(12), story(13), story(14, "官方发布"), story(15), story(16, complete=False)]
    )
    post(user, make(a))
    post(user, make(b, record="other", stance="refute"))
    post(user, make(c, record="vendor", role="vendor_test", stance="neutral"))
    post(user, make(d, record="mirror", role="repost", stance="neutral"))
    post(user, make(e, record="partial"))
    result = page(user)
    assert result["independent_on_page"] == 2 and result["assessment"] == "conflicting"
    assert d["id"] not in legacy(user)
    assert page(user, limit=2)["assessment"] == "partial"
    assert page(user, limit=1, offset=4)["assessment"] == "partial"
    assert page(user, topic="弦音-2.2")["total"] == 0


def test_unreviewed_and_wrong_channels_not_promoted(user):
    a, b = submit(user, [story(1), story(2, "官方发布")], review=False)
    post(user, make(a), 409)
    post(user, make(b), 409)
    post(user, make(a, role="rumor", stance="neutral"))
    assert not page(user)["items"][0]["verified"]
    assert page(user)["assessment"] == "unconfirmed"


@pytest.mark.parametrize("cause", ["edited", "removed", "receipt", "source_owner"])
def test_lost_evidence_never_rolls_back_to_prior_card(user, cause):
    a, b = submit(user, [story(1), story(2)])
    post(user, make(a))
    post(user, make(b, 2, "correct"))
    with user.state.db.begin() as db:
        if cause == "edited":
            db.execute(update(Article).where(Article.id == b["id"]).values(facts={"result": "假数据"}))
        elif cause == "receipt":
            db.execute(delete(Origin))
        elif cause == "source_owner":
            db.execute(update(Source).values(owner_id="elsewhere"))
        else:
            db.execute(delete(Article).where(Article.id == b["id"]))
    view = page(user)
    assert view["items"][0]["status"] == "unavailable" and not view["items"][0]["quote"]
    assert view["assessment"] == "unconfirmed" and a["id"] not in legacy(user)


def test_cross_owner_and_expired_session(user):
    (a,) = submit(user, [story(9)])
    post(user, make(a))
    overrides = user.client.app.dependency_overrides
    overrides[logged_in] = lambda: "other"
    try:
        post(user, make(a), 404)
        assert page(user)["total"] == 0
        owners = iter([OWNER, "other"])
        overrides[logged_in] = lambda: next(owners)
        page(user, 401)
    finally:
        overrides.pop(logged_in)


def test_read_race_and_atomic_rollback(user, monkeypatch):
    a, b = submit(user, [story(1), story(2)])
    post(user, make(a))
    real = news_changes._page
    once = True

    def race(*args):
        nonlocal once
        view = real(*args)
        if once:
            once = False
            news_changes.record(user.state.db, OWNER, NewsDecision(**make(None, 2, "withdraw")), NOW)
        return view

    monkeypatch.setattr(news_changes, "_page", race)
    page(user, 409)

    def stop(*_):
        raise RuntimeError("abort")

    monkeypatch.setattr(news_changes, "log", stop)
    with pytest.raises(RuntimeError):
        news_changes.record(user.state.db, OWNER, NewsDecision(**make(b, 3, "reopen")), NOW)
    assert page(user)["items"][0]["status"] == "withdrawn"


def test_concurrent_corrections_exactly_one_commit(user):
    a, b, c = submit(user, [story(1), story(2), story(3)])
    post(user, make(a))
    barrier = Barrier(2)

    def run(row):
        barrier.wait(timeout=5)
        try:
            return news_changes.record(
                user.state.db, OWNER, NewsDecision(**make(row, 2, "correct")), NOW
            ).result
        except AppError as e:
            return e.code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(run, [b, c])) == ["accepted", "revision_conflict"]
    with snapshot(user.state.db) as db:
        assert len(list(db.scalars(select(NewsChange)))) == 2
        assert len(list(db.scalars(select(Audit).where(Audit.action == "news_change")))) == 2


def test_republication_disclosed_only_in_excerpt(user):
    report = story(211).replace("独立记录首字延迟。", "转载厂商自测的首字延迟。")
    (a,) = submit(user, [report])
    post(user, make(a))
    assert page(user)["independent_on_page"] == 0
    assert page(user)["assessment"] == "unconfirmed"


def test_overlap_groups_do_not_depend_on_insertion_order(user):
    a, b, c = submit(user, [story(12), story(13), story(14)])
    for time, card, record, publisher, study in [
        (1, b, "b", "one", "y"),
        (2, c, "c", "two", "y"),
        (3, a, "a", "one", "x"),
    ]:
        news_changes.record(
            user.state.db,
            OWNER,
            NewsDecision(**make(card, record=record, publisher=publisher, study=study)),
            NOW + time,
        )
    assert page(user)["independent_on_page"] == 1


def test_persistent_directory_recovers_identifiers_without_old_quotes(paths):
    with offline(paths) as t:
        a, b, c = submit(t, [story(101), story(102), story(103)])
        post(t, make(a))
        post(t, make(b, 2, "correct"))
        post(t, make(c, record="other"))
        post(t, make(None, 3, "withdraw"))
    with offline(paths) as t:
        first = call(t, "news/records", "POST", limit=1)
        second = call(t, "news/records", "POST", offset=1, limit=1)
        assert first["more"] and not second["more"]
        assert first["items"][0]["record"] == "lab"
        assert second["items"][0]["record"] == "other"
        one = call(t, "news/records", "POST", article_id=a["id"])
        assert one["items"] == first["items"] and "quote" not in one["items"][0]
        assert one["items"][0]["revision"] == 3 and one["items"][0]["action"] == "withdraw"
        t.client.app.dependency_overrides[logged_in] = lambda: "other"
        try:
            assert not call(t, "news/records", "POST", article_id=a["id"])["items"]
        finally:
            t.client.app.dependency_overrides.pop(logged_in)


def test_withdrawn_or_republished_material_not_in_old_and_new_feed(user):
    (a,) = submit(user, [story(211).replace("独立记录首字延迟。", "转载另一家实验室。")])
    post(user, make(a))
    assert not legacy(user)
    assert not page(user)["items"][0]["verified"]


def test_schema_keeps_older_change_and_query_contracts(user):
    api = user.client.app.openapi()
    definitions = api["components"]["schemas"]
    assert "evidence" in definitions["Change"]["properties"]
    assert "project_id" in definitions["TopicQuery"]["properties"]
    assert "project_id" not in definitions["NewsTimelineQuery"]["properties"]
    for endpoint, name in (("changes", "NewsDecision"), ("timeline", "NewsTimelineQuery")):
        operation = api["paths"]["/api/v1/news/" + endpoint]["post"]
        schema = operation["requestBody"]["content"]["application/json"]["schema"]
        assert schema["$ref"] == "#/components/schemas/" + name
