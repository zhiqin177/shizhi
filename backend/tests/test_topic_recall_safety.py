"""2-16: a local suggestion never grants rights to review, quote or re-open a source."""

import json
from uuid import uuid4

import pytest
from library_support import call, consent, project, upload
from sqlalchemy import delete, select, update
from test_project_topics import OPEN, active, first, link, selected
from test_research_replay import offline
from test_topic_review import BASE, DOC, NO, YES, cancel, confirmed, enable, poll, submit, target

from app.api.routes import logged_in
from app.core.config import OWNER
from app.models.library import Edition, Entry, Origin, Project, ProjectLink
from app.models.tables import BrowserSession
from app.models.topic_review import TopicReview
from app.repositories.owned import writing
from app.services import topic_recall

ROUTE = "projects/topics/recall"


def query(p):
    return dict(project_id=p["id"], project_version=p["version"])


def recall(t, p, status=200, **extra):
    return call(t, ROUTE, "POST", status, **(query(p) | extra))


def position(p, item):
    return {
        **query(p),
        "key": "retrieval",
        **{k: item[k] for k in ("id", "version", "edition_id", "start", "end")},
    }


def test_login_and_wrong_owner_even_with_a_real_id(context):
    call(context, ROUTE, "POST", 401, project_id="a" * 32, project_version=1)


def test_owner_scope_includes_unlinked_but_never_another_library_or_project(user):
    mine = active(user)
    other = active(user)
    row = link(user, other, DOC)
    app = user.client.app
    try:
        app.dependency_overrides[logged_in] = lambda: "other-owner"
        outsider = active(user)
        outsider_row = link(user, outsider, "检索另一个资料库，首条是羊皮地图。")
        recall(user, mine, 404)
        result = recall(user, outsider)
        assert result["scanned"] == 1
        assert [r["id"] for r in result["items"]] == [outsider_row["id"]]
        assert row["id"] not in json.dumps(result)
    finally:
        app.dependency_overrides.clear()
    recall(user, outsider, 404)
    result = recall(user, mine)
    assert result["scanned"] == 1
    (hit,) = result["items"]
    assert hit["id"] == row["id"] and hit["state"] == "unlinked" and hit["linked"] is False
    assert outsider_row["id"] not in json.dumps(result)
    assert recall(user, other)["items"][0]["state"] == "ready"
    call(user, OPEN, "POST", 409, **position(mine, hit))
    call(
        user,
        BASE + "/preview",
        "POST",
        409,
        **query(mine),
        entry_id=row["id"],
        entry_version=row["version"],
    )
    with user.state.db() as db:
        assert db.scalars(select(ProjectLink.project_id)).all().count(mine["id"]) == 0
        assert db.scalar(select(TopicReview.id)) is None
    assert not user.accounts.calls and not user.calls


def test_changed_owner_in_final_reader_rejects_a_valid_page(user):
    p = active(user)
    link(user, p, DOC)
    app = user.client.app
    try:
        app.dependency_overrides[logged_in] = iter([OWNER, "other"]).__next__
        assert DOC not in json.dumps(recall(user, p, 401), ensure_ascii=False)
    finally:
        app.dependency_overrides.clear()


def test_real_login_revoked_after_discovery_returns_no_result(user, monkeypatch):
    p = active(user)
    link(user, p, DOC)
    read = topic_recall.read

    def expire(*args):
        page = read(*args)
        assert page.items[0].quote == DOC
        with writing(user.state.db) as db:
            db.execute(delete(BrowserSession))
        return page

    monkeypatch.setattr(topic_recall, "read", expire)
    assert DOC not in json.dumps(recall(user, p, 401), ensure_ascii=False)


@pytest.mark.parametrize("change", ["paused", "completed", "not_retrieval", "unfollowed"])
def test_current_active_retrieval_topic_is_required(user, change):
    if change in {"paused", "completed"}:
        p = active(user)
        current = call(user, "projects/" + p["id"], "PATCH", **consent(p), state=change)
        assert recall(user, p, 409)["error"]["code"] == "stale_version"
        assert recall(user, current, 409)["error"]["code"] == "not_active"
    elif change == "unfollowed":
        recall(user, project(user, follow=False, next_step="测试检索"), 409)
    else:
        p = project(user, next_step="不做检索，只测试图文理解")
        assert recall(user, p, 409)["error"]["code"] == "topic_unavailable"


@pytest.mark.parametrize(
    "change", ["origin", "wrong_owner", "wrong_digest", "edition", "missing", "manual"]
)
def test_no_unsupported_original_may_be_suggested(user, change):
    p = active(user)
    row = link(user, p, DOC)
    assert recall(user, p)["items"][0]["quote"] == DOC
    if change == "manual":
        call(
            user,
            "library/" + row["id"],
            "PATCH",
            **consent(row),
            body="手改的检索结果第一条是另一张图。",
        )
    else:
        with writing(user.state.db) as db:
            if change == "origin":
                db.execute(delete(Origin))
            elif change == "wrong_owner":
                db.execute(update(Origin).values(owner_id="other"))
            elif change == "wrong_digest":
                db.execute(update(Origin).values(digest="c" * 64))
            elif change == "edition":
                db.execute(delete(Edition))
            elif change == "missing":
                db.execute(update(Entry).values(missing="unavailable"))
    assert recall(user, p)["items"] == []


def test_filter_target_version_before_limit_and_keep_stage_separate(user):
    p = project(user, stage="交付 v9.7", next_step="验证检索 v2.1")
    expected = upload(user, "早期.md", "检索 v2.1，出现了两条错误。")["entry"]
    for n, ver in enumerate(("2.0", "2.10", "2.11", "9.7")):
        link(user, p, f"检索 v{ver} 实测，返回首条命中，前五条至少一条重复。", f"旧版{n}.md")
    page = recall(user, p, limit=1)
    assert [r["id"] for r in page["items"]] == [expected["id"]]
    assert not page["more_possible"] and page["next_cursor"] is None


@pytest.mark.parametrize("outcome", ["pending", "rejected", "accepted", "unavailable", "cancelled"])
def test_active_review_claim_is_not_discoverable_twice(user, monkeypatch, outcome):
    model_calls = []

    def reply(*_):
        model_calls.append(1)
        return {"rejected": NO, "unavailable": "bad"}.get(outcome, YES)

    enable(user, reply)
    p, row, ref = target(user)
    (hit,) = recall(user, p)["items"]
    assert hit["state"] == "ready" and hit["version"] == row["version"]
    assert not model_calls
    pos = position(p, hit)
    d = confirmed(user, ref)
    if outcome == "pending":
        monkeypatch.setattr(user.state.topic_workers, "submit", lambda *_: None)
    assert submit(user, d)["status"] == "pending"
    if outcome != "pending":
        assert poll(user, d) == ("accepted" if outcome == "cancelled" else outcome)
    if outcome == "cancelled":
        assert call(user, OPEN, "POST", **pos)["quote"] == DOC
        assert cancel(user, d) == "cancelled"
    for _ in range(2):
        assert recall(user, p)["items"] == []
    if outcome == "accepted":
        assert call(user, OPEN, "POST", **pos)["quote"] == DOC
        assert first(selected(user, p))[0]["id"] == row["id"]
    else:
        call(user, OPEN, "POST", 409, **pos)
        assert not first(selected(user, p))
    assert len(model_calls) == int(outcome != "pending")


def test_relink_can_be_suggested_again_but_cannot_restore_old_approval(user):
    enable(user, lambda *_: YES)
    p, row, ref = target(user)
    hit = recall(user, p)["items"][0]
    pos = position(p, hit)
    d = confirmed(user, ref)
    submit(user, d)
    assert poll(user, d) == "accepted"
    route = "library/" + row["id"] + "/project"
    detached = call(user, route, "PUT", **consent(row), linked=False, project_id=p["id"])
    assert recall(user, p)["items"][0]["state"] == "unlinked"
    call(user, OPEN, "POST", 409, **pos)
    attached = call(user, route, "PUT", **consent(detached), linked=True, project_id=p["id"])
    (updated,) = recall(user, p)["items"]
    assert updated["state"] == "ready" and updated["version"] == attached["version"] > hit["version"]
    assert not first(selected(user, p))
    call(user, OPEN, "POST", 409, **position(p, updated))
    submit(user, d, 409)


def test_withdrawn_after_restart_is_neither_requeued_nor_cited(paths):
    with offline(paths) as t:
        t.state = t.client.app.state
        enable(t, lambda *_: YES)
        p, _, ref = target(t)
        pos = position(p, recall(t, p)["items"][0])
        d = confirmed(t, ref)
        submit(t, d)
        assert poll(t, d) == "accepted"
        assert cancel(t, d) == "cancelled"
    with offline(paths) as t:
        assert recall(t, p)["items"] == []
        call(t, OPEN, "POST", 409, **pos)


@pytest.mark.parametrize(
    "change", ["pause", "unlink", "relink", "origin", "edition", "edit", "entry_owner", "claim"]
)
def test_change_between_read_snapshots_vetoes_page(user, monkeypatch, change):
    p, row, ref = target(user)
    original = topic_recall._candidate
    changed = []
    if change == "claim":
        enable(user, lambda *_: pytest.fail("no dispatch"))
        monkeypatch.setattr(user.state.topic_workers, "submit", lambda *_: None)
        d = confirmed(user, ref)

    def mutate(*args):
        hit = original(*args)
        if changed:
            return hit
        changed.append(hit.id)
        if change == "claim":
            submit(user, d)
        else:
            with writing(user.state.db) as db:
                if change == "pause":
                    db.execute(update(Project).values(state="paused"))
                elif change == "unlink":
                    db.execute(delete(ProjectLink))
                elif change == "relink":
                    db.execute(update(ProjectLink).values(id=uuid4().hex))
                elif change == "origin":
                    db.execute(delete(Origin))
                elif change == "edition":
                    db.execute(delete(Edition))
                elif change == "edit":
                    db.execute(update(Entry).values(version=99, body="新的检索记录。"))
                elif change == "entry_owner":
                    db.execute(update(Entry).values(owner_id="other"))
        return hit

    monkeypatch.setattr(topic_recall, "_candidate", mutate)
    error = recall(user, p, 409)
    assert changed == [row["id"]]
    assert DOC not in json.dumps(error, ensure_ascii=False)


@pytest.mark.parametrize("actual", ["v2.10", "v2.1.4", "v2.1"])
def test_window_end_must_not_turn_a_longer_release_into_a_match(user, actual):
    p = project(user, next_step="验证检索 v2.1")
    lead = "检索实测，首条为自行车目录。"
    body = lead.ljust(316, "甲") + actual + "。"
    assert body[:320].endswith("v2.1")
    row = upload(user, "跨窗.md", body)["entry"]
    items = recall(user, p)["items"]
    assert [r["id"] for r in items] == ([row["id"]] if actual == "v2.1" else [])
    if items:
        assert items[0]["state"] == "local_only"


def test_version_crossing_a_window_survives_in_the_overlap(user):
    p = project(user, next_step="验证检索 v2.10")
    body = "甲" * 316 + "v2.10 实测检索，命中率九成。"
    upload(user, "跨窗.md", body)
    (hit,) = recall(user, p)["items"]
    assert "v2.10" in hit["quote"] == body[hit["start"] : hit["end"]]
    assert hit["state"] == "local_only"
