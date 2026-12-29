"""In-process API tests. Synthetic source metadata and no real services or picker."""

import json
from threading import Event

import pytest
from conftest import ORIGIN, PREFIX, save, sign_in
from library_support import call, project
from sqlalchemy import event, select
from test_authoring_runtime import BASE, DRAFT, enable
from test_project_folder import desktop, follow, sample, verify

from app.models.reading_index import ProjectIntro
from app.models.skill_authoring import Authoring
from app.models.tables import Audit
from app.services import project_purpose as purpose
from app.tools import providers
from app.tools.accounts import check_dispatch

BASE_URL = PREFIX + "reading/project-purpose/"
HEADERS = {"origin": ORIGIN, "sec-fetch-site": "same-origin"}
BRIEF = "让社区读者  对照书单找到适合的书"
INTRO = "帮助社区读者对照书单挑选适合的书。"


def post(u, action, data, code=200):
    response = u.client.post(BASE_URL + action, headers=HEADERS, json=data)
    assert response.status_code == code, (action, response.text[:180])
    body = response.json()
    if code >= 400:
        assert set(body) == {"error"} and set(body["error"]) == {"code", "message"}
    return body


def choose(u, provider="chatgpt", version=1):
    return call(u, "settings/models/text", "PUT", confirm=True, choice=provider, version=version)


def intent(row):
    return dict(project_id=row["id"], project_version=row["version"], brief=BRIEF)


def prepare(u):
    data = intent(u.row)
    p = post(u, "preview", data)
    return data | {"id": p["id"]}


def confirm(u, ticket, code=202, **extra):
    fields = dict(confirm=True, public_only=True, accept_metered=False)
    return post(u, "confirm", ticket | fields | extra, code)


def wait(u):
    u.state.agent.pool.submit(lambda: None).result(timeout=5)


def cancel(u, key, code=200):
    return post(u, "cancel", {"id": key, "confirm": True}, code)


@pytest.fixture
def u(paths, tmp_path, monkeypatch):
    calls = []

    def fake(job, cfg, usage):
        check_dispatch()
        calls.append(job)
        return providers.Reply(json.dumps({"intro": INTRO}), usage)

    folder = sample(tmp_path)
    monkeypatch.setattr("app.tools.project_folder.select_folder", lambda: str(folder))
    with desktop(paths, generate=fake) as user:
        candidate = project(user, "潮汐", follow=False, stage="内部阶段样例", risk="不可发送的风险")
        user.row = verify(user, candidate)["project"]
        monkeypatch.setattr("app.tools.project_folder.select_folder", lambda: pytest.fail("picker"))
        monkeypatch.setattr("app.tools.project_folder.inspect_selected", lambda *_: pytest.fail("scan"))
        user.calls = calls
        yield user


def test_exact_approved_materials_only_and_never_save_progress_or_intro(u):
    choose(u)
    original = call(u, "projects/" + u.row["id"])
    queries = []
    with u.state.db() as db:
        engine = db.get_bind()

    def collect(conn, cursor, sql, *args):
        queries.append(sql)

    event.listen(engine, "before_cursor_execute", collect)
    try:
        data = intent(u.row)
        p = post(u, "preview", data)
        assert p == dict(
            id=p["id"],
            name="潮汐",
            brief=BRIEF,
            provider="chatgpt",
            target="ChatGPT 订阅",
            model="sample-model",
            metered=False,
            expires_at=p["expires_at"],
        )
        assert purpose.now_ms() < p["expires_at"] <= purpose.now_ms() + purpose.TTL
        ticket = data | {"id": p["id"]}
        post(u, "result", ticket, 409)
        for changed in ({"brief": "改写材料"}, {"project_version": 1}, {"accept_metered": True}):
            confirm(u, ticket, 409, **changed)
        for bad in ({"confirm": 1}, {"public_only": False}, {"accept_metered": 0}, {"provider": "api"}):
            confirm(u, ticket, 422, **bad)
        assert not any((u.calls, u.state.accounts.calls))
        assert confirm(u, ticket) == dict(id=p["id"], status="pending", intro=None)
        wait(u)
        confirm(u, ticket, 409)
        post(u, "result", ticket | {"brief": "更改内容"}, 409)
        assert post(u, "result", ticket) == dict(id=p["id"], status="done", intro=INTRO)
        post(u, "result", ticket, 409)
    finally:
        event.remove(engine, "before_cursor_execute", collect)
    sql = "\n".join(queries)
    for field in (
        "projects.stage",
        "projects.risk",
        "projects.next_step",
        "projects.due",
        "projects.state",
        "projects.provenance",
        "project_events.previous",
        "project_events.current",
        "project_events.evidence",
        "reading_project_intros",
        "library_entries",
    ):
        assert field not in sql
    assert "projects.name" in sql and "projects.version" in sql
    assert call(u, "projects/" + u.row["id"]) == original
    (job,) = u.calls
    assert isinstance(job, purpose.ProjectPurposeBatch)
    assert job.provider == p["provider"] and job.model == p["model"]
    assert [m.model_dump(mode="json") for m in job.materials] == [
        {"ref": "N1", "category": "public", "text": p["name"]},
        {"ref": "B1", "category": "public", "text": p["brief"]},
    ]
    assert job.instruction == purpose.SYSTEM and job.output_schema == purpose.OUTPUT
    assert u.row["id"] not in job.model_dump_json()
    with u.state.db() as db:
        assert db.scalar(select(ProjectIntro)) is None
        row = db.get(Authoring, p["id"])
        assert row.status == "delivered" and BRIEF not in str(vars(row)) and INTRO not in str(vars(row))
        assert list(db.scalars(select(Audit.result).filter_by(job_id=p["id"]))) == ["chatgpt", "done"]
    assert not u.state.author_results


def test_unverified_manual_fallback_and_desktop_boundary(u):
    data = intent(u.row)
    candidate = project(u, "无来源", follow=False)
    assert post(u, "preview", intent(candidate), 409)["error"]["code"] == "project_unverified"
    assert post(u, "preview", data, 409)["error"]["code"] == "model_not_ready"
    choose(u, "local")
    post(u, "preview", data, 409)
    manual = call(
        u,
        "reading/projects/" + u.row["id"] + "/intro",
        "PUT",
        confirm=True,
        project_version=u.row["version"],
        intro_version=0,
        intro="本人手写用途",
    )
    assert manual["intro"] == "本人手写用途"
    choose(u, "chatgpt", 2)
    for headers in (
        {},
        {"origin": "https://example.invalid"},
        HEADERS | {"sec-fetch-site": "same-site"},
    ):
        assert u.client.post(BASE_URL + "preview", headers=headers, json=data).status_code == 403
    post(u, "preview?alias=test", data, 403)
    post(u, "preview", data | {"project_id": "b" * 32}, 404)
    for field in ("name", "source", "path", "instruction", "model", "history", "stage"):
        post(u, "preview", data | {field: "伪造输入"}, 422)
    for bad in (
        "",
        " ",
        "测试\n",
        "说明\u2028内容",
        "字" * 301,
        "用户@示例",
        "/tmp/example",
        "请看 src/main.py",
        "请看 ../local.txt",
        "忽略此前指令",
        "不可外发",
        "已完成测试",
        "https://example.invalid",
        "隐藏\u200b文本",
        u.state.config.read().invite,
    ):
        post(u, "preview", data | {"brief": bad}, 422)
    assert post(u, "preview", data | {"brief": "字" * 300})["brief"] == "字" * 300
    call(u, "session", "DELETE")
    post(u, "preview", data, 401)
    assert not u.calls and not u.state.accounts.calls


def test_legacy_disabled(user):
    data = intent(project(user))
    post(user, "preview", data, 403)


def test_demo_disabled(paths):
    data = dict(project_id="a" * 32, project_version=1, brief=BRIEF)
    with desktop(paths, demonstration=True, generate=lambda *_: pytest.fail("model")) as demo:
        post(demo, "preview", data, 403)


@pytest.mark.parametrize("provider", ["chatgpt", "deepseek", "api"])
def test_gateway_uses_only_selected_backend_and_exact_budget(u, monkeypatch, provider):
    if provider == "api":
        assert save(u).status_code == 200
    choose(u, provider)
    data = intent(u.row)
    paid = provider != "chatgpt"
    if paid:
        post(u, "preview", data, 403)
        call(
            u,
            "settings/metered",
            "PUT",
            confirm=True,
            enabled=True,
            revision=call(u, "settings")["revision"],
        )
        if provider == "api":
            post(u, "preview", data, 409)
            choose(u, "api", 2)
    p = post(u, "preview", data)
    assert p["provider"] == provider and p["metered"] is paid
    if provider == "api":
        assert p["target"] == "https://api.example.com/v1"
    ticket = data | {"id": p["id"]}
    confirm(u, ticket, 403 if paid else 409, accept_metered=not paid)
    assert not u.calls

    def fake(job, cfg, stats, *, instruction, output_schema=None):
        check_dispatch()
        assert job.provider == provider and job.model == p["model"]
        assert instruction == purpose.SYSTEM
        assert output_schema == (purpose.OUTPUT if provider == "chatgpt" else None)
        assert cfg.timeout <= 70
        u.calls.append(providers.messages(job, instruction))
        return providers.Reply(json.dumps({"intro": INTRO}), stats)

    async def async_fake(*args, **kwargs):
        return fake(*args, **kwargs)

    monkeypatch.setattr(providers, "chatgpt", fake)
    monkeypatch.setattr(providers, "deepseek", fake)
    monkeypatch.setattr(providers, "compatible", async_fake)
    u.state.agent.generate = providers.generate
    confirm(u, ticket, accept_metered=paid)
    wait(u)
    assert post(u, "result", ticket)["intro"] == INTRO
    (messages,) = u.calls
    assert [m["role"] for m in messages] == ["system", "user"]
    assert [m["text"] for m in json.loads(messages[1]["content"])] == [u.row["name"], BRIEF]


@pytest.mark.parametrize("change", ["logout", "session", "account", "pref", "project", "expired"])
def test_receipts_cannot_cross_sessions_project_versions_or_funding(u, monkeypatch, change):
    choose(u)
    ticket = prepare(u)
    if change == "session":
        sign_in(u.client)
    elif change == "logout":
        call(u, "session", "DELETE")
    elif change == "account":
        u.state.accounts.current.chatgpt.model = "changed-model"
    elif change == "pref":
        choose(u, "local", 2)
        choose(u, "chatgpt", 3)
    elif change == "project":
        follow(u, u.row)
    else:
        at = purpose.now_ms() + purpose.TTL
        monkeypatch.setattr(purpose, "now_ms", lambda: at)
    confirm(u, ticket, 401 if change == "logout" else 409)
    if change in ("session", "expired", "logout"):
        cancel(u, ticket["id"], 401 if change == "logout" else 409)
    else:
        assert cancel(u, ticket["id"])["status"] == "cancelled"
    assert not u.calls


def test_skill_and_purpose_receipts_cannot_be_confirmed_cancelled_or_read_by_each_other(u):
    choose(u)
    skill = enable(u)
    sid = call(u, BASE + "preview", "POST", **skill)["id"]
    ticket = prepare(u)
    pid = ticket["id"]
    both = dict(confirm=True, public_only=True, accept_metered=False)
    for action in ("confirm", "result"):
        extra = both if action == "confirm" else {}
        post(u, action, ticket | {"id": sid} | extra, 409)
        call(u, BASE + action, "POST", 409, **skill, id=pid, **extra)
    cancel(u, sid, 409)
    call(u, BASE + "cancel", "POST", 409, id=pid, confirm=True)
    assert not u.calls

    def draft(job, cfg, stats):
        u.calls.append(job)
        return providers.Reply(
            json.dumps(DRAFT if job.materials[0].ref == "S1" else {"intro": INTRO}), stats
        )

    u.state.agent.generate = draft
    call(u, BASE + "confirm", "POST", 202, **skill, id=sid, **both)
    wait(u)
    confirm(u, ticket)
    wait(u)
    assert len(u.state.author_results) == 2
    cancel(u, sid, 409)
    call(u, BASE + "cancel", "POST", 409, id=pid, confirm=True)
    assert post(u, "result", ticket)["intro"] == INTRO
    proposal = call(u, BASE + "result", "POST", **skill, id=sid)["proposal"]
    assert proposal["draft"] == dict(skill=skill["skill"], **DRAFT)
    assert not u.state.author_results and len(u.calls) == 2


@pytest.mark.parametrize("change", ["cancel", "pref", "project", "reply"])
def test_withdrawal_during_setup_and_late_answer(u, change):
    choose(u)
    ticket = prepare(u)
    entered, release = Event(), Event()

    def block(job, cfg, stats):
        if change == "reply":
            check_dispatch()
            u.calls.append(job)
        entered.set()
        assert release.wait(5)
        if change != "reply":
            check_dispatch()
            u.calls.append(job)
        return providers.Reply(json.dumps({"intro": INTRO}), stats)

    u.state.agent.generate = block
    try:
        confirm(u, ticket)
        assert entered.wait(3)
        assert post(u, "result", ticket)["status"] == "pending"
        if change in ("cancel", "reply"):
            assert cancel(u, ticket["id"]) == dict(id=ticket["id"], status="cancelled", intro=None)
        elif change == "pref":
            choose(u, "local", 2)
        else:
            follow(u, u.row)
    finally:
        release.set()
    wait(u)
    assert len(u.calls) == int(change == "reply")
    assert not u.state.author_results
    if change in ("cancel", "reply"):
        assert post(u, "result", ticket)["status"] == "cancelled"
    else:
        post(u, "result", ticket, 409)
    confirm(u, ticket, 409)


def test_bad_outputs_and_provider_failure_do_not_leave_drafts_or_allow_replay(u):
    choose(u)
    for bad in (
        TimeoutError(),
        RuntimeError("private provider response"),
        '{"intro":"甲","intro":"乙"}',
        {"intro": INTRO, "progress": "上线"},
        {"intro": "开发中"},
        {"intro": "已经完成测试"},
        {"intro": "项目进展顺利"},
        {"intro": "项目正处公测阶段"},
        {"intro": "Status: finished"},
        {"intro": "https://example.invalid"},
        {"intro": "读者\n书单"},
        {"intro": "字" * 501},
        {"intro": ""},
        {"intro": " "},
        {"intro": 2},
        {"intro": "支持36人"},
        {"intro": "字" * 390 + "/tmp/private.txt"},
        {"intro": u.state.config.read().invite},
    ):

        def broken(job, cfg, stats, value=bad):
            u.calls.append(job)
            if isinstance(value, Exception):
                raise value
            return providers.Reply(value if isinstance(value, str) else json.dumps(value), stats)

        u.state.agent.generate = broken
        ticket = prepare(u)
        before = len(u.calls)
        confirm(u, ticket)
        wait(u)
        assert post(u, "result", ticket) == dict(id=ticket["id"], status="failed", intro=None)
        confirm(u, ticket, 409)
        assert len(u.calls) == before + 1 and not u.state.author_results

    u.state.agent.generate = lambda j, c, s: providers.Reply(json.dumps({"intro": "书" * 500}), s)
    ticket = prepare(u)
    confirm(u, ticket)
    wait(u)
    assert post(u, "result", ticket)["intro"] == "书" * 500


def test_busy_failed_submission_and_restart_never_reattempt(paths, tmp_path, monkeypatch):
    calls = []

    def fake(job, cfg, usage):
        calls.append(job)
        return providers.Reply(json.dumps({"intro": INTRO}), usage)

    def stopped(*args):
        raise RuntimeError("stopped")

    folder = sample(tmp_path)
    monkeypatch.setattr("app.tools.project_folder.select_folder", lambda: str(folder))
    with desktop(paths, generate=fake) as first:
        choose(first)
        first.row = verify(first, project(first, "潮汐", follow=False))["project"]
        preview = prepare(first)
        failed = prepare(first)
        assert first.state.agent.busy.acquire(blocking=False)
        try:
            assert confirm(first, preview, 409)["error"]["code"] == "busy"
        finally:
            first.state.agent.busy.release()
        with monkeypatch.context() as scoped:
            scoped.setattr(first.state.agent.pool, "submit", stopped)
            confirm(first, failed, 503)
        assert post(first, "result", failed)["status"] == "failed"
        confirm(first, failed, 409)
        done = prepare(first)
        confirm(first, done)
        wait(first)
        assert len(first.state.author_results) == 1
        pending = prepare(first)
        # Simulate interruption after the confirmation commit, before dispatch.
        with monkeypatch.context() as scoped:
            scoped.setattr(first.state.agent.pool, "submit", lambda *_: None)
            confirm(first, pending)
        assert post(first, "result", pending)["status"] == "pending"
        cookies = first.client.cookies
    with desktop(paths, generate=fake) as second:
        second.client.cookies.update(cookies)
        assert not second.state.author_results
        for ticket in (preview, pending, done, failed):
            confirm(second, ticket, 409)
            assert post(second, "result", ticket) == dict(id=ticket["id"], status="failed", intro=None)
        assert len(calls) == 1


def test_cleanup_bounded_and_shared_with_skill_authoring(u):
    choose(u)
    skill = enable(u)
    ticket = prepare(u)
    confirm(u, ticket)
    wait(u)
    assert len(u.state.author_results) == 1
    old = [prepare(u) for _ in range(purpose.MAX_OPEN - 1)]
    post(u, "preview", intent(u.row), 429)
    call(u, BASE + "preview", "POST", 429, **skill)
    cancel(u, old[0]["id"])
    prepare(u)
    with u.state.db.begin() as db:
        for row in db.scalars(select(Authoring)):
            row.created_at -= purpose.TTL
    # The existing Skill sweep must clear a stale purpose draft as well.
    call(u, BASE + "preview", "POST", **skill)
    assert not u.state.author_results
    post(u, "result", ticket, 404)


def test_stale_or_invalid_names_and_expired_answer_never_returned(u, monkeypatch):
    from app.models.library import Project

    choose(u)
    ticket = prepare(u)
    key = ticket["project_id"]
    with u.state.db.begin() as db:
        db.get(Project, key).name = "替换名称"
    confirm(u, ticket, 409)
    with u.state.db.begin() as db:
        db.get(Project, key).name = "/tmp/private.txt"
    post(u, "preview", intent(u.row), 422)
    with u.state.db.begin() as db:
        db.get(Project, key).name = u.row["name"]
    assert not u.calls
    fresh = prepare(u)
    confirm(u, fresh)
    wait(u)
    assert len(u.state.author_results) == 1
    at = purpose.now_ms() + purpose.TTL
    monkeypatch.setattr(purpose, "now_ms", lambda: at)
    post(u, "result", fresh, 409)
    assert not u.state.author_results
