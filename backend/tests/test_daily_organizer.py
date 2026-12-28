"""The daily reader has a narrower authority than the original organizer API."""

import pytest
from conftest import ORIGIN, PREFIX, sign_in
from library_support import call, project
from sqlalchemy import select
from test_organizer import SOURCE, A, before, response, seed, send
from test_reading_feed import detail, page
from test_topic_frontier import METHOD, NOTICE
from test_topic_frontier import seed as deliver

from app.core.config import OWNER
from app.models.insights import Article, ArticleOrigin
from app.models.library import Project, now_ms
from app.models.organizer import OrganizerRun
from app.repositories.owned import writing
from app.services import organizer
from app.tools import providers

ROOT = "home/organizer/"


@pytest.fixture
def desk(user, monkeypatch):
    user.client.headers["origin"] = ORIGIN
    user.queue = []
    user.sent = []
    monkeypatch.setattr(
        user.state.agent.pool, "submit", lambda fn, *args: user.queue.append((fn, args))
    )
    monkeypatch.setattr(organizer, "probe", lambda *_: pytest.fail("no automatic checks"))

    def model(req, cfg, usage, **opts):
        assert isinstance(req, providers.SubscriptionBatch)
        user.sent.append(providers.messages(req, opts["instruction"])[1])
        return response(req, cfg, usage)

    monkeypatch.setattr(providers, "chatgpt", model)
    return user


def dispatch(desk):
    fn, args = desk.queue.pop()
    fn(*args)


def preview(desk, *items, status=200, **extra):
    return call(desk, ROOT + "preview", "POST", status, items=list(items), **extra)


def confirm(desk, run, status=202, **extra):
    fields = {"revision": run["revision"], "confirm": True, **extra}
    return call(desk, ROOT + run["id"] + "/confirm", "POST", status, **fields)


def test_today_local_signals_and_exact_public_material_only(desk):
    item = seed(desk)
    seed(desk, question=True, text=A)
    assert not page(desk, daily_only=True)["project_signals"]
    p = project(desk, "蓝舟小组", next_step="在虚构场地核对首字延迟")
    first = page(desk, daily_only=True)
    (row,) = first["items"]
    assert first["project_signals"] == {
        row["key"]: dict(
            project_id=p["id"], name=p["name"], basis="next_step", term="延迟", saved_version=0
        )
    }
    assert "虚构场地" not in str(first)
    assert not page(desk)["project_signals"]
    assert not call(desk, ROOT + "latest")["latest"]
    run = preview(desk, item)
    assert run["schema_version"] == "home.organizer.v1"
    assert run["can_confirm"] and run["provider"] == "chatgpt"
    assert run["sources"] == [{**item, "ref": "N1", "title": row["title"]}]
    assert run["materials"] == [dict(ref="N1", category="public", text=SOURCE)]
    assert not desk.sent and not desk.queue and not desk.accounts.calls
    confirm(desk, run, 422, confirm=1)
    confirm(desk, run, 422, accept_metered=True)
    confirm(desk, run, 409, revision="changed")
    assert confirm(desk, run)["state"] == "queued"
    assert not desk.sent and len(desk.queue) == 1
    dispatch(desk)
    confirm(desk, run, 409)
    done = call(desk, ROOT + run["id"])
    assert done == call(desk, ROOT + "latest")["latest"] == preview(desk, item)
    assert done["state"] == "done" and done["summary"]["items"][0]["quote"] in SOURCE
    assert len(desk.sent) == 1 and not desk.calls
    assert SOURCE in str(desk.sent)
    for hidden in (p["id"], p["name"], "虚构场地", A, item["id"], "test.example"):
        assert hidden not in str(desk.sent)
    again = page(desk, daily_only=True)
    assert again["items"][0]["summary_kind"] == "ai"
    assert again["items"][0]["daily_original"] == row["daily_original"]
    assert detail(desk, row["key"], daily_only=True)["item"]["version"] == row["version"]
    call(
        desk,
        "bookmarks/" + item["id"],
        "PUT",
        200,
        confirm=True,
        version=0,
        project_id=p["id"],
        article_version=item["version"],
    )
    linked = page(desk, daily_only=True, project_id=p["id"])
    assert linked["project_signals"][row["key"]]["basis"] == "linked"
    assert linked["items"][0]["favorite"] and linked["items"][0]["project_ids"] == [p["id"]]
    assert len(desk.sent) == 1


def test_unrelated_unfollowed_and_other_owner_do_not_create_matches(desk):
    seed(desk)
    project(desk, "虚构园林", stage="选择花盆")
    project(desk, "延迟测量", follow=False)
    with writing(desk.state.db) as db:
        db.add(Project(owner_id="another", name="弦音", state="active", stage="延迟"))
    assert not page(desk, daily_only=True)["project_signals"]
    assert not desk.calls and not desk.sent and not desk.queue


def test_cross_domain_rejected_even_if_old_run_contains_only_public_articles(desk):
    item = seed(desk)
    private = seed(desk, text=A, question=True)
    preview(desk, private, status=422)
    preview(desk, {**private, "source": "article"}, status=404)
    preview(desk, seed(desk, owner="another"), status=404)
    preview(desk, item, item, status=422)
    preview(desk, {**item, "text": "自填材料"}, status=422)
    preview(desk, item, status=422, provider="api")
    for prior in (before(desk, item), before(desk, private)):
        call(desk, ROOT + prior["id"], status=404)
        confirm(desk, prior, 404)
    assert not call(desk, ROOT + "latest")["latest"]
    run = preview(desk, item)
    call(desk, "organizer/" + run["id"], status=404)
    send(desk, run, 404)
    with writing(desk.state.db) as db:
        db.get(OrganizerRun, run["id"]).owner_id = "another"
    call(desk, ROOT + run["id"], status=404)
    confirm(desk, run, 404)
    assert not call(desk, ROOT + "latest")["latest"]
    assert not desk.queue and not desk.sent


def test_session_desktop_and_query_required(context, monkeypatch):
    call(context, ROOT + "latest", status=401)
    sign_in(context.client)
    item = seed(context)
    preview(context, item, status=403)
    context.client.headers["origin"] = ORIGIN
    call(context, ROOT + "latest", status=403, force="1")
    monkeypatch.setattr(context.state, "demonstration", True)
    context.client.cookies.set("shizhi_demo", context.client.cookies.get("shizhi_session"))
    preview(context, item, status=403)
    call(context, ROOT + "latest", status=403)


@pytest.mark.parametrize("failure", ["unverified", "exhausted", "metered", "missing"])
def test_unverified_preview_cannot_dispatch(desk, failure):
    if failure == "missing":
        desk.accounts.current = None
    elif failure == "unverified":
        desk.accounts.current.chatgpt.authenticated = False
    else:
        desk.accounts.current.chatgpt.state = failure
    run = preview(desk, seed(desk))
    assert run["state"] == "fallback" and run["error"]["code"] == "check_required"
    assert run["materials"] and not run["can_confirm"]
    confirm(desk, run, 409)
    assert not desk.sent and not desk.calls and not desk.queue


@pytest.mark.parametrize("change", ["logout", "revoked", "withdrawn", "expired"])
def test_recheck_between_consent_and_dispatch(desk, change):
    run = preview(desk, seed(desk))
    confirm(desk, run)
    if change == "logout":
        assert desk.client.request("DELETE", PREFIX + "session", json={}).status_code == 200
        sign_in(desk.client)
    elif change == "revoked":
        desk.accounts.current.chatgpt.state = "exhausted"
    else:
        with writing(desk.state.db) as db:
            if change == "withdrawn":
                db.scalar(select(ArticleOrigin)).current = False
            else:
                db.get(OrganizerRun, run["id"]).created_at -= 31 * 60 * 1000
    dispatch(desk)
    after = call(desk, ROOT + run["id"])
    assert after["state"] == "fallback" and not after["summary"]
    if change == "withdrawn":
        assert not after["sources"] and not after["materials"]
    assert not desk.queue and not desk.sent and not desk.calls


def test_source_order_and_manual_correction(desk):
    deliver(desk.state.db, [NOTICE, METHOD], OWNER, now_ms())
    items = [
        {"source": "article", "id": row["id"], "version": row["version"]}
        for row in page(desk, daily_only=True)["items"]
    ]
    run = preview(desk, *items)
    assert len(items) == 2
    assert [r["id"] for r in run["sources"]] == [i["id"] for i in items]
    with writing(desk.state.db) as db:
        db.get(Article, items[0]["id"]).reviewed = True
    confirm(desk, run, 409)
    preview(desk, items[0], status=409)
    assert not call(desk, ROOT + run["id"])["sources"]
    assert not desk.sent and not desk.queue
