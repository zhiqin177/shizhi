"""2-10 crosses login, progress, retrieval, provenance and active article boundaries."""

import json

import pytest
from library_support import call, consent, project, upload
from sqlalchemy import delete, update
from test_research_replay import offline
from test_topic_frontier import NOW, TEST, seed

from app.api.routes import logged_in
from app.core.config import OWNER
from app.models.library import Entry, Origin, Project, ProjectLink, Proposal
from app.models.workspace import CaptureBase, WorkspaceLink
from app.repositories.owned import writing
from app.services import project_topics

ROUTE = "projects/topics"
OPEN = ROUTE + "/reference"
TEXT = "青帆检索实测，改写问法后漏掉2篇报告。"


def page(t, status=200, **kw):
    return call(t, ROUTE, "POST", status, **kw)


def active(t):
    return project(t, "青帆", next_step="比较检索效果", stage="原型")


def link(t, p, text=TEXT, filename="样例.md"):
    row = upload(t, filename, text)["entry"]
    return call(
        t, "library/" + row["id"] + "/project", "PUT", **consent(row), linked=True, project_id=p["id"]
    )


def selected(t, p):
    return page(t, project_id=p["id"], project_version=p["version"])["projects"][0]


def first(plan):
    return plan["topics"][0]["materials"]


def locate(plan):
    ref = first(plan)[0]
    return {
        "project_id": plan["id"],
        "project_version": plan["version"],
        "key": plan["topics"][0]["key"],
        **{k: ref[k] for k in ("id", "version", "edition_id", "start", "end")},
    }


def test_real_round_trip_only_one_same_name_project_and_no_unlinked_reports(paths):
    with offline(paths) as t:
        p = active(t)
        other = active(t)
        link(t, p)
        upload(t, "独立.md", "检索实测结果为 79 条。")
        first_pass = page(t)
        assert first_pass["total"] == 2 and first_pass["schema_version"] == "topics.v1"
        assert first(selected(t, other)) == []
        plan = selected(t, p)
        assert first(plan)[0]["quote"] == TEXT
        assert first(plan)[0]["kind"] == "original" and len(first(plan)) == 1
        assert "79 条" not in json.dumps(first_pass, ensure_ascii=False)
    with offline(paths) as t:
        assert page(t) == first_pass
        assert call(t, OPEN, "POST", **locate(plan)) == first(plan)[0]
        assert call(t, OPEN, "POST", 409, **(locate(plan) | {"project_id": other["id"]}))["error"]
        assert call(t, OPEN, "POST", 409, **(locate(plan) | {"start": 1}))["error"]


def test_conflicting_unadopted_proposals_cannot_define_topics_or_deadlines(user):
    p = project(user, next_step="检查检索", risk="隐私泄露", due="2026-12-27")

    def propose(marker, risk, due):
        with writing(user.state.db) as db:
            db.add(
                Proposal(
                    owner_id=OWNER,
                    project_id=p["id"],
                    fields={"risk": risk, "due": due},
                    digest=marker * 64,
                    effective_at=1000,
                    evidence=[],
                )
            )

    propose("a", "来自候选的图片", "2026-11-28")
    one = selected(user, p)
    assert one["risk"] == "隐私泄露" and one["due"] == p["due"]
    assert sorted(one["pending"]) == ["due", "risk"]
    propose("b", "来自候选的工具调用", None)
    two = selected(user, p)
    assert sorted(two["conflicts"]) == ["due", "risk"]
    assert two["due"] is None and two["urgency"] == "undated" and not two["risk"]
    assert [t["key"] for t in two["topics"]] == ["retrieval"]
    assert "来自候选" not in json.dumps(two, ensure_ascii=False)


@pytest.mark.parametrize("state", ["paused", "completed"])
def test_inactive_project_and_old_selection_are_unavailable(user, state):
    project(user, "未跟进", follow=False)
    p = active(user)
    link(user, p)
    pos = locate(selected(user, p))
    call(user, "projects/" + p["id"], "PATCH", **consent(p), state=state)
    assert page(user)["total"] == 0
    page(user, 409, project_id=p["id"])
    call(user, OPEN, "POST", 409, **pos)


@pytest.mark.parametrize("operation", ["delete", "edit", "unlink"])
def test_current_body_only_and_stale_jump_refused(user, operation):
    p = active(user)
    row = link(user, p)
    route = "library/" + row["id"]
    pos = locate(selected(user, p))
    if operation == "delete":
        call(user, route, "DELETE", **consent(row))
    elif operation == "unlink":
        call(user, route + "/project", "PUT", **consent(row), linked=False, project_id=p["id"])
    else:
        call(user, route, "PATCH", **consent(row), body=TEXT.replace("2篇", "7篇"))
    call(user, OPEN, "POST", 409, **pos)
    plan = selected(user, p)
    if operation == "edit":
        ref = first(plan)[0]
        assert ref["kind"] == "manual" and "7篇" in ref["quote"]
        assert ref["edition_id"] != pos["edition_id"]
        assert any("原始依据" in m for m in plan["topics"][0]["missing"])
    else:
        assert not first(plan)


def test_never_trust_client_scope_owner_or_quote(user):
    p = active(user)
    link(user, p)
    pos = locate(selected(user, p))
    for item in [
        {"owner_id": OWNER},
        {"limit": True},
        {"version": 1},
        {"offset": -1},
        {"project_version": 1},
        {"project_id": p["id"], "offset": 1},
        {"projects": []},
        {"limit": 6},
    ]:
        page(user, 422, **item)
    call(user, OPEN, "POST", 422, **pos, quote=TEXT)
    app = user.client.app
    try:
        app.dependency_overrides[logged_in] = lambda: "another"
        assert not page(user)["projects"]
        page(user, 404, project_id=p["id"])
        call(user, OPEN, "POST", 404, **pos)
        for endpoint, body in [(ROUTE, {}), (OPEN, pos)]:
            people = iter([OWNER, "another"])
            app.dependency_overrides[logged_in] = people.__next__
            call(user, endpoint, "POST", 401, **body)
    finally:
        app.dependency_overrides.clear()


def test_login_required(context):
    page(context, 401)


@pytest.mark.parametrize("mode", ["project", "link", "edition", "evidence", "content", "news"])
def test_changes_during_read_veto_the_entire_answer(user, monkeypatch, mode):
    p = active(user)
    row = link(user, p)
    original = project_topics._build

    def mutate(*args):
        result = original(*args)
        with writing(user.state.db) as db:
            if mode == "project":
                db.execute(update(Project).where(Project.id == p["id"]).values(state="paused"))
            if mode == "link":
                db.execute(delete(ProjectLink).where(ProjectLink.entry_id == row["id"]))
            if mode == "edition":
                db.execute(update(Entry).where(Entry.id == row["id"]).values(version=99))
            if mode == "evidence":
                db.execute(delete(Origin).where(Origin.entry_id == row["id"]))
            if mode == "content":
                db.execute(update(Entry).where(Entry.id == row["id"]).values(body="其他文字"))
        if mode == "news":
            monkeypatch.setattr(project_topics, "frontier", lambda *_: [{"invalidated": True}])
        return result

    monkeypatch.setattr(project_topics, "_build", mutate)
    assert "青帆" not in json.dumps(page(user, 409), ensure_ascii=False)


def test_only_saved_progress_orders_pages_and_no_project_does_not_hide_news(user, monkeypatch):
    monkeypatch.setattr(user.state.scheduler, "clock", lambda: NOW)
    seed(user.state.db, [TEST], owner=OWNER, at=NOW)
    base = page(user)
    assert not base["projects"] and base["breakthroughs"][0]["kind"] == "benchmark"
    assert base["news_path"] == "/api/v1/news"
    empty = project(user, "无日期")
    dated = project(user, "有日期", due="2024-09-28")
    one = page(user, limit=1)
    two = page(user, limit=1, offset=1)
    assert one["total"] == 2
    assert one["projects"][0]["id"] == dated["id"]
    assert two["projects"][0]["id"] == empty["id"] and not two["projects"][0]["topics"]
    assert base["breakthroughs"] == one["breakthroughs"]
    assert not user.calls and not user.accounts.calls


def test_hidden_example_failed_workspace_not_mixed(user):
    CaptureBase.metadata.create_all(user.state.db.kw["bind"])
    keys = []
    for i, (mode, hidden, error) in enumerate(
        [
            ("example", False, ""),
            ("current", True, ""),
            ("current", False, "unavailable"),
            ("current", False, ""),
        ]
    ):
        pid = active(user)["id"]
        keys.append(pid)
        with writing(user.state.db) as db:
            db.add(
                WorkspaceLink(
                    owner_id=OWNER,
                    project_id=pid,
                    mode=mode,
                    identity=str(i) * 64,
                    hidden=hidden,
                    error=error,
                    facts={"conflicts": ["next_step"]},
                    observed_at=1,
                    activity={},
                )
            )
    result = page(user)
    assert result["total"] == 1 and result["projects"][0]["id"] == keys[-1]
    assert not result["projects"][0]["topics"]


def test_unsupported_is_not_a_finding(user):
    p = active(user)
    link(user, p, "检索评测方案及后续讨论提纲。")
    assert not first(selected(user, p))


@pytest.mark.parametrize("route", [ROUTE, OPEN])
def test_session_closed_mid_read_cannot_disclose_project(user, route):
    from sqlalchemy import event

    from app.models.tables import BrowserSession

    p = active(user)
    link(user, p)
    body = {} if route == ROUTE else locate(selected(user, p))
    db = user.state.db
    engine = db.kw["bind"]
    revoked = []

    def close(_conn, _cursor, sql, *unused):
        if revoked or "from library_entries" not in sql.lower():
            return
        revoked.append(True)
        with writing(db) as other:
            assert (
                other.execute(delete(BrowserSession).where(BrowserSession.owner_id == OWNER)).rowcount
                == 1
            )

    event.listen(engine, "before_cursor_execute", close)
    try:
        assert call(user, route, "POST", 401, **body)["error"]["code"] == "login_required"
        assert revoked
    finally:
        event.remove(engine, "before_cursor_execute", close)


def test_disputed_due_cannot_displace_a_confirmed_deadline(user):
    p = project(user, "待定", due="2021-01-01", next_step="研究检索")
    other = project(user, "已确定", due="2026-12-28", next_step="研究检索")
    with writing(user.state.db) as db:
        for i in (1, 2):
            db.add(
                Proposal(
                    owner_id=OWNER,
                    project_id=p["id"],
                    fields={"due": f"2026-08-0{i}"},
                    digest=str(i) * 64,
                    evidence=[],
                    effective_at=1000,
                )
            )
    assert page(user, limit=1)["projects"][0]["id"] == other["id"]
    two = page(user, offset=1, limit=1)["projects"][0]
    assert two["id"] == p["id"] and two["due"] is None


def test_hint_words_are_not_matched_across_report_versions(user):
    p = project(user, next_step="验证检索 v2.1")
    link(user, p, "检索 v2.0 实测结果为 8 篇。", "另一版.md")
    link(user, p, "检索 v2.1 实测结果为 7 篇。", "本版.md")
    assert [r["quote"] for r in first(selected(user, p))] == ["检索 v2.1 实测结果为 7 篇。"]
