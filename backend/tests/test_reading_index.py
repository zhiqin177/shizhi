"""Reading entry points using owner-scoped HTTP requests and real SQLite restarts."""

from types import SimpleNamespace

import pytest
from conftest import FakeAccounts, open_client, sign_in
from library_support import call, consent, project, upload
from sqlalchemy import select, update

from app.core.config import OWNER, Paths
from app.main import create_app
from app.models.library import Project, ProjectEvent
from app.models.reading_index import Visit
from app.repositories.owned import writing
from app.services import projects

PROJ = "reading/projects"
HIST = "reading/history"


def describe(t, p, intro="供门店在周末记录剩余库存。", rev=0, code=200):
    return call(
        t,
        PROJ + "/" + p["id"] + "/intro",
        "PUT",
        code,
        project_version=p["version"],
        intro_version=rev,
        confirm=True,
        intro=intro,
    )


def timeline(t, p, code=200, **values):
    return call(t, PROJ + "/" + p["id"] + "/timeline", "POST", code, **values)


def mark(t, item, position=3010, version=0, code=200):
    return call(
        t,
        HIST,
        "PUT",
        code,
        confirm=True,
        key="entry:" + item["id"],
        source_version=item["version"],
        position=position,
        visit_version=version,
    )


def history(t, **fields):
    return call(t, HIST, "POST", **fields)


def test_summary_changes_neither_progress_nor_pending_state(user):
    p = project(user, stage="调研", next_step="约访", due="2026-12-30", risk="时间偏短")
    old = call(user, "projects/" + p["id"])
    assert call(user, PROJ)["projects"][0]["intro_version"] == 0
    a = describe(user, p)
    assert a["intro"] and a["intro_version"] == 1 and a["stage"] == p["stage"]
    assert call(user, "projects/" + p["id"]) == old
    describe(user, p, code=409)
    assert timeline(user, p)["project"] == a
    assert describe(user, p, "", 1)["intro_version"] == 2
    assert not call(user, PROJ)["projects"][0]["intro"]
    completed = call(user, "projects/" + p["id"], "PATCH", state="completed", **consent(p))
    describe(user, p, rev=2, code=409)
    assert describe(user, completed, rev=2)["state"] == "completed"
    assert timeline(user, p)["project"]["state"] == "completed"


@pytest.mark.parametrize("bad", ["a" * 501, "两段\n分开", "密码：虚构凭据示例"])
def test_intro_guard(user, bad):
    describe(user, project(user), intro=bad, code=422)


def test_full_history_same_timestamp_and_invalid_cursor(user):
    p = project(user)
    with writing(user.state.db) as db:
        r = db.get(Project, p["id"])
        for i in range(115):
            prev = projects.snapshot(r)
            r.stage = "进度" + str(i)
            projects.event(db, r, "edit", prev, projects.manual_evidence())
        db.flush()
        db.execute(update(ProjectEvent).values(created_at=300))
    q = project(user, "无关项目")
    page = timeline(user, p, limit=37)
    assert page["events"][0]["current"]["stage"] == "进度114"
    timeline(user, q, 409, before=page["next_before"])
    ids = []
    while True:
        ids.extend(e["id"] for e in page["events"])
        if not page["next_before"]:
            break
        page = timeline(user, p, before=page["next_before"], limit=37)
    assert len(set(ids)) == len(ids) == 116
    assert page["events"][-1]["previous"] is None


def test_visit_update_and_history_removed_without_deleting_entry(user):
    e = upload(user, "小径.md", "小径向东，树林在西边。")["entry"]
    assert not history(user)["items"]
    first = mark(user, e)
    assert first["position"] == 3010 and first["item"]["id"] == e["id"]
    mark(user, e, code=409)
    mark(user, e, 10001, 1, 422)
    again = mark(user, e, 4500, first["version"])
    assert again["version"] == 2 and again["id"] == first["id"]
    assert history(user)["items"] == [again]
    call(user, HIST + "/" + first["id"], "DELETE", 409, **consent(first))
    call(user, HIST + "/" + again["id"], "DELETE", **consent(again))
    assert not history(user)["items"]
    assert call(user, "library/" + e["id"])["id"] == e["id"]


def test_version_updates_reset_scroll_and_deleted_source_disappears(user):
    e = upload(user, "清晨.md", "到店时仍下着小雨。")["entry"]
    mark(user, e)
    edited = call(user, "library/" + e["id"], "PATCH", **consent(e), body="现在已经放晴。")
    mark(user, e, 4000, 1, 409)
    current = history(user)["items"][0]
    assert current["position"] == 0 and current["changed"]
    assert "下着小雨" not in str(current)
    call(user, "library/" + e["id"], "DELETE", **consent(edited))
    assert not history(user)["items"]


def test_visits_paginated_and_owner_scoped(user):
    for i in range(4):
        mark(user, upload(user, f"记录{i}.md", f"这是第{i}天的记录。")["entry"])
    with writing(user.state.db) as db:
        rows = list(db.scalars(select(Visit)))
        rows[0].owner_id = "other"
        assert all(row.owner_id == OWNER for row in rows[1:])
        for row in rows:
            row.updated_at = 40
    page = history(user, limit=2)
    next_page = history(user, limit=2, before=page["next_before"])
    assert not next_page["next_before"]
    assert {v["id"] for v in page["items"] + next_page["items"]} == {r.id for r in rows[1:]}
    call(user, HIST + "/" + rows[0].id, "DELETE", 404, version=1, confirm=True)


def test_project_description_and_reading_progress_reopen(tmp_path):
    path = Paths(tmp_path / "store", tmp_path / ".env")
    for i in range(2):
        with open_client(create_app(path, accounts=FakeAccounts())) as c:
            sign_in(c)
            t = SimpleNamespace(client=c)
            if not i:
                p = project(t)
                e = upload(t, "长桥.md", "长桥下面有小船经过。")["entry"]
                a = describe(t, p)
                v = mark(t, e)
            assert call(t, PROJ)["projects"] == [a]
            assert history(t)["items"] == [v]


LOCATE = HIST + "/locate"


def test_seek_by_key_keeps_percent_and_exact_quote_separate_across_upgrade(paths):
    from test_companion import BODY, PLACES, QUOTE, positions
    from test_research_replay import offline

    with offline(paths) as t:
        entry, _, west = positions(t)
        key = "entry:" + entry["id"]
        where = PLACES + "/by-entry/" + entry["id"]
        empty = call(t, LOCATE, "POST", key=key)
        assert not empty["visit_version"] and not empty["previous_id"]
        assert not empty["pin"] and not history(t)["items"]
        save = call(t, where, "PUT", confirm=True, **west)
        bookmark = call(t, LOCATE, "POST", key=key)
        assert bookmark["previous_id"] == save["id"]
        assert bookmark["pin"]["span"]["start"] == BODY.rindex(QUOTE)
        assert bookmark["pin"]["span"]["utf16_start"] == BODY.rindex(QUOTE) + 1
        assert not bookmark["position"] and not bookmark["visit_changed"]
        visit = mark(t, entry, 8400)
        mark(t, upload(t, "别篇.txt", "另一篇没有引文。")["entry"], 1520)
    with offline(paths) as t:
        result = call(t, LOCATE, "POST", key=key, source_version=entry["version"])
        assert result["position"] == 8400 and result["pin"] == bookmark["pin"]
        assert result["visit_id"] == visit["id"] and result["visit_version"] == visit["version"]
        assert not result["place_changed"] and not result["visit_changed"]
        edited = call(t, "library/" + entry["id"], "PATCH", body="已改版。", **consent(entry))
        call(t, LOCATE, "POST", 409, key=key, source_version=entry["version"])
    with offline(paths) as t:
        changed = call(t, LOCATE, "POST", key=key)
        assert changed["visit_changed"] and changed["place_changed"]
        assert not changed["pin"] and changed["position"] == 0 and QUOTE not in str(changed)
        newer = mark(t, edited, 450, changed["visit_version"])
        updated = call(t, LOCATE, "POST", key=key)
        assert updated["position"] == 450 and not updated["visit_changed"] and updated["place_changed"]
        call(t, HIST + "/" + newer["id"], "DELETE", **consent(newer))
        call(t, "library/" + entry["id"], "DELETE", **consent(edited))
        call(t, LOCATE, "POST", 409, key=key)


def test_locate_public_article_uses_its_own_history_and_revocation(user, monkeypatch):
    from test_news_changes import NOW, make, post, story, submit

    from app.models.library import now_ms

    monkeypatch.setattr(user.state.scheduler, "clock", lambda: max(NOW, now_ms()))
    a, b = submit(user, [story(210), story(240)])
    post(user, make(a))
    key = "article:" + a["id"]
    at = call(user, LOCATE, "POST", key=key)
    call(
        user,
        HIST,
        "PUT",
        key=key,
        source_version=at["source_version"],
        confirm=True,
        visit_version=0,
        position=3480,
    )
    found = call(user, LOCATE, "POST", key=key)
    assert found["position"] == 3480 and not found["pin"] and not found["place_changed"]
    post(user, make(b, 2, "correct", stance="refute"))
    call(user, LOCATE, "POST", 409, key=key)
    post(user, make(None, 3, "withdraw"))
    call(user, LOCATE, "POST", 409, key="article:" + b["id"])


def test_location_owner_and_revalidation(user, monkeypatch):
    from test_companion import PLACES, positions

    from app.models.companion import ReadingPlace
    from app.services import reading_index

    entry, a, _ = positions(user)
    key = "entry:" + entry["id"]
    mark(user, entry)
    call(user, PLACES + "/by-entry/" + entry["id"], "PUT", confirm=True, **a)
    with writing(user.state.db) as db:
        db.execute(update(ReadingPlace).values(owner_id="other"))
        db.execute(update(Visit).values(owner_id="other"))
    at = call(user, LOCATE, "POST", key=key)
    assert not at["pin"] and not at["position"] and not at["visit_id"] and not at["previous_id"]
    original = reading_index.locate

    def race(*args):
        result = original(*args)
        with writing(user.state.db) as db:
            db.execute(update(Visit).values(owner_id=OWNER))
        return result

    monkeypatch.setattr(reading_index, "locate", race)
    call(user, LOCATE, "POST", 409, key=key)


def test_location_rejects_foreign_source_and_extra_arguments(user):
    from test_organizer import A, seed

    foreign = seed(user, owner="other", question=True, text=A)
    key = "entry:" + foreign["id"]
    call(user, LOCATE, "POST", 409, key=key)
    call(user, LOCATE, "POST", 422, key=key, owner="other")
    call(user, LOCATE, "POST", 422, key=key, source_version=True)
    call(user, LOCATE, "POST", 422, key="entry:../")
    assert not user.calls and not user.accounts.calls


def test_location_needs_login(context):
    call(context, LOCATE, "POST", 401, key="entry:" + "a" * 32)
