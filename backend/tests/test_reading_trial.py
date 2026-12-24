"""Trial only. Isolated roots, mock-model tests and denied external requests."""

import json
import time
from threading import Event
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.repositories.owned import writing
from app.schemas.contracts import State
from app.tools.providers import Reply
from reading_trial import model
from reading_trial.materials import PAPERS, SOURCES, TRIAL_EVENTS, discover
from reading_trial.storage import COOKIE, Profile, Run, prepare
from reading_trial.web import application

P = PAPERS["memory"]
DEMO_ANSWER = dict(answer="不能确定。还需要负责人明确改期。", ref="P3", quote="助手会把它标成备选")
FREE = "留意松塔周报的排版"


def client_at(root, *, live=True):
    return TestClient(
        application(root, live=live),
        base_url="http://127.0.0.1:8476",
        headers={"X-Shizhi-Action": "1"},
        client=("127.0.0.1", 49305),
    )


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.delenv("SHIZHI_INSTANCE_DIR", raising=False)

    def denied(*args, **kwargs):
        raise AssertionError("Unmocked model access")

    monkeypatch.setattr(model, "probe", denied)
    monkeypatch.setattr(model.providers, "chatgpt", denied)


@pytest.fixture
def c(tmp_path):
    with client_at(tmp_path) as cm:
        assert cm.get("/phone").status_code == 200
        yield cm


def get(c, url="/trial/state"):
    r = c.get(url)
    assert r.status_code == 200
    return r.json()


def post(c, target, body, expected=200):
    response = c.post("/trial/" + target, json=body)
    assert response.status_code == expected, response.json().get("error", {}).get("code")
    if expected != 200:
        assert set(response.json()) == {"error"} and set(response.json()["error"]) == {
            "code",
            "message",
        }
    return response.json()


def message(text="", paper=P, **kw):
    attrs = dict(
        request=uuid4().hex,
        page=paper.key if paper else "notes",
        article=paper.key if paper else "",
        version=paper.version if paper else "",
        text=text,
    )
    return {**attrs, **kw}


def consent(c, choice=1):
    run = post(c, "preview", dict(article=P.key, choice=choice))
    assert run["can_confirm"] and run["state"] == "waiting"
    return {k: run[k] for k in ("id", "revision")} | {"confirm": True}


def wait(c, ident):
    until = time.monotonic() + 4
    while time.monotonic() < until:
        result = get(c, "/trial/jobs/" + ident)
        if result["state"] not in {"running", "queued"}:
            return result
        time.sleep(0.01)
    raise AssertionError("trial not settled")


def source(c, kind, action="active", expected=200, **kw):
    key = next(row["key"] for row in SOURCES.values() if row["kind"] == kind)
    body = dict(action=action, key=key, version=get(c)["revision"], confirm=True)
    return post(c, "source", body | kw, expected)


def stub(monkeypatch, answer=DEMO_ANSWER, *, states=("available",), hold=None):
    calls, lookups = [], []

    def account(provider):
        i = min(len(lookups), len(states) - 1)
        lookups.append(provider)
        return SimpleNamespace(state=states[i], model="test-trial", authenticated=True)

    def ask(batch, cfg, stats, *, instruction, output_schema):
        calls.append((batch, instruction, output_schema))
        stats.attempted = True
        if hold:
            hold.wait(timeout=3)
        if isinstance(answer, Exception):
            raise answer
        return Reply(json.dumps(answer, ensure_ascii=False), stats)

    monkeypatch.setattr(model, "probe", account)
    monkeypatch.setattr(model.providers, "chatgpt", ask)
    return calls, lookups


def test_trial_only_loopback_and_no_original_endpoints(tmp_path):
    with client_at(tmp_path) as app:
        assert app.get("/trial/state").status_code == 401
        assert app.get("/", headers={"Host": "elsewhere.example"}).status_code == 403
        assert app.get("/", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
        home = app.get("/")
        assert "httponly" in home.headers["set-cookie"].lower()
        assert "samesite=strict" in home.headers["set-cookie"].lower()
        assert "connect-src 'self'" in home.headers["content-security-policy"]
        assert app.get("/api/v1/library").status_code == 404
        assert app.get("/story/absent").status_code == 404
        assert app.get("/reader-assets/reading.v1.txt").status_code == 404
        assert (
            app.post(
                "/trial/preview", json={}, headers={"Origin": "https://elsewhere.example"}
            ).status_code
            == 403
        )
        assert app.post("/trial/talk", json={}, headers={"X-Shizhi-Action": ""}).status_code == 403
        assert app.post("/trial/talk", json=message("a" * 8300)).status_code == 413


def test_only_marker_directory(tmp_path, monkeypatch):
    (tmp_path / "unrelated").touch()
    with pytest.raises(RuntimeError):
        prepare(tmp_path)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["unrelated"]
    link = tmp_path / "link"
    link.symlink_to(tmp_path)
    with pytest.raises(RuntimeError):
        prepare(link)
    monkeypatch.setenv("SHIZHI_INSTANCE_DIR", str(tmp_path))
    with pytest.raises(RuntimeError):
        prepare(tmp_path / "other")
    assert not (tmp_path / "other").exists()


def test_recognition_uses_evidence_not_brand():
    candidates = discover()
    assert [x["kind"] for x in candidates] == ["project", "news", "research", "unavailable"]
    assert "3 个会话" in candidates[0]["detail"]
    assert all(n in candidates[0]["evidence"] for n in ("Orca", "Codex", "DeepSeek Harness"))
    renamed = [{**item, "app": "示例工具"} for item in TRIAL_EVENTS if item["kind"] != "installed"]
    assert [r["kind"] for r in discover(renamed)] == ["project", "news", "research"]
    assert discover([{"kind": "activity", "app": "Orca", "session": "hello"}]) == []
    a = TRIAL_EVENTS[0]
    projects = discover([a, dict(a, product="different"), dict(a, workspace="another")])
    assert len(projects) == 3 and len({p["key"] for p in projects}) == 3
    status = next(e for e in TRIAL_EVENTS if e["kind"] == "status")
    conflict = discover([a, status, dict(status, next="改动文档")])[0]
    assert conflict["nameplate"] == "进度待核对" and not conflict["content"]


def test_sources_owner_revision_undo_and_progress(c):
    first = get(c)
    assert all(x["state"] == "pending" for x in first["sources"])
    assert [a["key"] for a in first["articles"]] == ["memory", "anchor", "news", "thread"]
    for false in (0, 1, "true", None, False):
        source(c, "project", expected=422, confirm=false)
    source(c, "unavailable", expected=422)
    source(c, "project", "ignored")
    q = message("项目做到哪了？", None, page="sources")
    assert "没有确认" in post(c, "talk", q)["answer"]
    source(c, "project", expected=409, version=first["revision"])
    after = source(c, "project")
    assert after["articles"][0]["topic"] == "阅读"
    assert "找回旧摘记" in post(c, "talk", dict(q, request=uuid4().hex))["answer"]
    source(c, "research")
    assert "字体" in post(c, "talk", message("研究有哪些", None))["answer"]
    after = source(c, "project", "pending")
    assert first["articles"] == after["articles"]


def test_unconfirmed_or_withdrawn_entries_do_not_leak(c):
    r = PAPERS["recheck"]
    preview = dict(article=r.key, choice=1)
    post(c, "preview", preview, 404)
    post(c, "talk", message("记下这段", r), 404)
    result = source(c, "news")
    assert len(result["articles"]) == 5
    note = post(c, "talk", message("记下这段", r, page="home"))
    ident = post(c, "preview", preview)["id"]
    after = source(c, "news", "pending")
    assert not after["notes"] and not after["turns"] and r.key not in after["available"]
    assert c.get("/trial/jobs/" + ident).status_code == 404
    post(c, "talk", message("和上一篇对比", previous=r.key), 404)
    assert source(c, "news")["notes"][0]["id"] == note["id"]


def test_only_this_browser_can_see_notes_and_confirm(c, monkeypatch):
    calls, probes = stub(monkeypatch)
    note = post(c, "talk", message("记下：" + FREE))
    body = consent(c)
    old = get(c)["scope"]
    c.cookies.clear()
    assert c.get("/trial/state").status_code == 401
    assert c.get("/phone").status_code == 200
    now = get(c)
    assert not now["notes"] and not now["turns"] and now["scope"] != old
    post(c, "undo", dict(id=note["id"], confirm=True), 404)
    post(c, "confirm", body, 404)
    assert c.get("/trial/jobs/" + body["id"]).status_code == 404
    assert not calls and not probes


def test_selected_quote_save_retry_and_undo(c):
    quote = "确定改到周五"
    req = message("请帮我把这句记下来", paragraph=3, quote=quote)
    v = post(c, "talk", req)
    assert v["saved"] and v["note"] == quote and v["quote"] == quote
    assert post(c, "talk", req) == v and len(get(c)["notes"]) == 1
    post(c, "talk", dict(req, paragraph=2, quote=""), 409)
    for false in (1, "true", None, False):
        post(c, "undo", dict(id=v["id"], confirm=false), 422)
    assert not post(c, "undo", dict(id=v["id"], confirm=True))["notes"]
    assert not post(c, "talk", req)["saved"]
    post(c, "undo", dict(id=v["id"], confirm=True), 409)
    thought = post(c, "talk", message("记下：" + FREE, paragraph=4))
    assert thought["note"] == FREE and thought["quote"] == P.paragraphs[3]


@pytest.mark.parametrize(
    "text", ["记下这段", "把这个观点记一下", "请帮我记录这段话", "把它存下来", "加入摘记", "收藏这段"]
)
def test_positive_writing(c, text):
    turn = post(c, "talk", message(text, paragraph=3))
    assert turn["kind"] == "note" and turn["note"] == P.paragraphs[2]


@pytest.mark.parametrize(
    "text",
    [
        "不用记",
        "这段是什么意思？",
        "别保存",
        "先不要记下",
        "记录一下吗？",
        "我觉得这段不错",
        "保存会改变日期吗？",
    ],
)
def test_no_accidental_saves(c, text):
    turn = post(c, "talk", message(text, paragraph=3))
    assert not turn["saved"] and not get(c)["notes"]
    if text.startswith("我觉得"):
        assert turn["kind"] == "clarify"
        assert post(c, "talk", message(text, paragraph=3, intent="note"))["note"] == text


def test_followups_are_scoped_to_selected_article(c):
    assert post(c, "talk", message("测试数据怎么样"))["paragraph"] == 4
    assert post(c, "talk", message("然后呢？"))["paragraph"] == 5
    assert not post(c, "talk", message("记下刚才的回答", PAPERS["thread"]))["saved"]
    saved = post(c, "talk", message("把你的回答记一下"))
    assert saved["note"] == P.paragraphs[4] and saved["paragraph"] == 5
    assert post(c, "talk", message("不相关的地理名词"))["paragraph"] == 0
    compare = post(c, "talk", message("和上一篇有何不同？", previous="anchor"))
    assert "页松" in compare["answer"] and "周五" in compare["answer"]


@pytest.mark.parametrize(
    ("extra", "status"),
    [
        (dict(article="thread"), 422),
        (dict(page="notes"), 422),
        (dict(article=""), 422),
        (dict(paragraph=7), 422),
        (dict(paragraph=True), 422),
        (dict(version="outdated"), 409),
        (dict(quote="别的文字", paragraph=3), 422),
        (dict(quote="周五"), 422),
        (dict(example=1), 422),
        (dict(extra="anything"), 422),
        (dict(text="a" * 701), 422),
    ],
)
def test_rejects_inconsistent_input(c, extra, status):
    post(c, "talk", message("记下这段") | extra, status)
    assert not get(c)["notes"]


def test_preview_never_sends_text_or_arbitrary_material(c, monkeypatch):
    calls, probes = stub(monkeypatch)
    post(c, "talk", message("记下：" + FREE))
    for body in (
        dict(text=FREE),
        dict(materials=[]),
        dict(chat=FREE),
        dict(provider="api"),
        dict(choice=True),
        dict(choice=8),
    ):
        post(c, "preview", dict(article="memory", choice=1) | body, 422)
    post(c, "talk", message(example=1), 409)
    b = consent(c)
    assert consent(c) == b
    for bad in (False, 1, "true", None):
        post(c, "confirm", b | dict(confirm=bad), 422)
    post(c, "confirm", dict(b, revision="invalid"), 409)
    post(c, "confirm", dict(b, question=FREE), 422)
    assert not calls and not probes
    with writing(c.app.state.db) as session:
        session.get(Run, b["id"]).created_at = 0
    post(c, "confirm", b, 409)
    assert not get(c, "/trial/jobs/" + b["id"])["can_confirm"]


def test_confirmed_qa_followup_and_local_projection(c, monkeypatch):
    calls, probes = stub(monkeypatch, states=("unknown", "available"))
    post(c, "talk", message("记下：" + FREE))
    b = consent(c)
    post(c, "confirm", b)
    result = wait(c, b["id"])
    assert result["state"] == "done" and result["summary"] == DEMO_ANSWER
    assert probes == ["chatgpt", "chatgpt"] and len(calls) == 1
    batch, prompt, schema = calls[0]
    assert batch.model == "test-trial"
    assert batch.materials == model.canonical("memory", 1)
    assert FREE not in prompt + str(batch.materials)
    assert not schema["additionalProperties"]
    assert all(m.category == "public" for m in batch.materials)
    post(c, "confirm", b, 409)
    assert get(c)["available"]["memory"] == [1]
    for ask in (message(example=1), message("“周五也可以”就是确定改期了？")):
        answer = post(c, "talk", ask)
        assert answer["kind"] == "model" and answer["answer"] == DEMO_ANSWER["answer"]
    assert answer["matched"] == P.question
    note = post(c, "talk", message("记下刚才的回答"))
    assert note["note"] == DEMO_ANSWER["answer"] and note["quote"] == DEMO_ANSWER["quote"]
    follow = consent(c, 2)
    preview = get(c, "/trial/jobs/" + follow["id"])
    assert [m["ref"] for m in preview["materials"]][-2:] == ["H1", "Q1"]
    assert preview["materials"][-2]["text"] == P.question
    assert len(calls) == 1
    c.cookies.clear()
    c.get("/phone")
    post(c, "talk", message(example=1), 409)
    assert not get(c)["turns"] and not get(c)["available"]["memory"]
    with writing(c.app.state.db) as session:
        session.get(Run, b["id"]).showcase = True
    assert post(c, "talk", message(example=1))["quote"] == DEMO_ANSWER["quote"]
    assert c.get("/trial/jobs/" + b["id"]).status_code == 404
    assert not get(c)["notes"] and len(calls) == 1


@pytest.mark.parametrize(
    "answer",
    [
        dict(DEMO_ANSWER, ref="P1"),
        dict(DEMO_ANSWER, ref="A0"),
        dict(DEMO_ANSWER, quote="这是原文中根本不存在的一句"),
        dict(DEMO_ANSWER, answer="会议推迟了 888 分钟"),
        dict(DEMO_ANSWER, answer="查看 https://example.com/"),
        dict(DEMO_ANSWER, extra="不支持的字段"),
        dict(DEMO_ANSWER, answer="<div>注入标记</div>"),
        TimeoutError(),
        RuntimeError("内部失败详情"),
    ],
)
def test_invalid_answer_timeout_or_provider_failure_never_retried(c, monkeypatch, answer):
    calls, _ = stub(monkeypatch, answer)
    b = consent(c)
    post(c, "confirm", b)
    out = wait(c, b["id"])
    assert out["state"] == "fallback" and out["error"] and out["summary"] is None
    assert "内部失败详情" not in str(out)
    assert not get(c)["available"]["memory"]
    assert len(calls) == 1 and out["usage"]["attempted"]
    post(c, "confirm", b, 409)


def test_invalid_segment_and_duplicate_key(c):
    cfg = c.app.state.config.read()
    raw = json.dumps(DEMO_ANSWER, ensure_ascii=False)
    assert model.parse_answer(raw, "memory", 5, cfg).ref == "P3"
    with pytest.raises(ValueError):
        model.parse_answer(raw, "memory", 4, cfg)
    with pytest.raises(ValueError):
        model.parse_answer('{"ref":"P2",' + raw[1:], "memory", 1, cfg)


def test_busy_and_no_replay(c, monkeypatch):
    gate = Event()
    calls, _ = stub(monkeypatch, hold=gate)
    b = consent(c)
    try:
        post(c, "confirm", b)
        post(c, "confirm", b, 409)
        assert get(c)["unfinished"][0]["id"] == b["id"]
    finally:
        gate.set()
    assert wait(c, b["id"])["state"] == "done" and len(calls) == 1


@pytest.mark.parametrize("state", ["unknown", "exhausted", "metered", "unavailable"])
def test_no_alternate_provider(c, monkeypatch, state):
    calls, probes = stub(monkeypatch, states=(state,))
    b = consent(c)
    post(c, "confirm", b)
    assert wait(c, b["id"])["state"] == "fallback"
    assert not calls and len(probes) == (2 if state == "unknown" else 1)


def test_offline_cannot_trigger_a_call(tmp_path, monkeypatch):
    calls, probes = stub(monkeypatch)
    with client_at(tmp_path, live=False) as app:
        app.get("/")
        out = post(app, "preview", dict(article="memory", choice=1))
        assert not out["can_confirm"] and out["state"] == "fallback"
        post(app, "confirm", dict(id=out["id"], revision=out["revision"], confirm=True), 403)
        assert not calls and not probes


def test_restart_reopens_notes_decisions_and_interrupts_queued_never_replays(tmp_path, monkeypatch):
    calls, probes = stub(monkeypatch)
    with client_at(tmp_path) as app:
        app.get("/")
        existing = app.cookies.get(COOKIE)
        source(app, "news")
        note = post(app, "talk", message("记下这段", paragraph=3))
        done = consent(app)
        post(app, "confirm", done)
        assert wait(app, done["id"])["state"] == "done"
        stale = consent(app, 2)
        preview = consent(app, 5)
        with writing(app.app.state.db) as session:
            session.get(Run, stale["id"]).state = State.RUNNING
    with client_at(tmp_path) as reopened:
        reopened.cookies.set(COOKIE, existing)
        snapshot = get(reopened)
        assert snapshot["notes"] == [note] and len(snapshot["articles"]) == 5
        assert snapshot["available"]["memory"] == [1]
        assert snapshot["interrupted"] == [stale["id"]]
        assert not snapshot["unfinished"] and len(calls) == len(probes) == 1
        assert get(reopened, "/trial/jobs/" + stale["id"])["state"] == "fallback"
        assert get(reopened, "/trial/jobs/" + preview["id"])["state"] == "waiting"
        with writing(reopened.app.state.db) as session:
            session.scalar(select(Profile)).expires = 0
        assert reopened.get("/trial/state").status_code == 401
        reopened.get("/")
        assert not get(reopened)["notes"]


def test_source_and_note_in_view_are_checked_by_owner_and_visibility(c):
    key = next(key for key, row in SOURCES.items() if row["kind"] == "research")
    res = post(c, "talk", message("这里能读取什么？", None, page="sources", focus=key))
    assert "示例导出" in res["answer"] and "豆包" in res["answer"]
    post(c, "talk", message("这一条讲了什么？", None, focus=key), 404)
    source(c, "research")
    assert "字体变大" in post(c, "talk", message("这一条讲了什么？", None, focus=key))["answer"]
    note = post(c, "talk", message("记下：" + FREE, paragraph=3))
    post(c, "talk", message("记下：这是另一条", None))
    picked = post(c, "talk", message("这一条讲了什么？", None, focus=note["id"]))
    assert FREE in picked["answer"] and P.title in picked["answer"]
    assert "周五也可以" in post(c, "talk", message("原句是什么？", None, focus=note["id"]))["answer"]
    post(c, "talk", message("这条说了什么", focus=note["id"]), 409)
    backup = c.cookies.get(COOKIE)
    c.cookies.clear()
    c.get("/")
    post(c, "talk", message("这一条讲了什么？", None, focus=note["id"]), 404)
    c.cookies.clear()
    c.cookies.set(COOKIE, backup)
    post(c, "undo", dict(id=note["id"], confirm=True))
    post(c, "talk", message("这一条讲了什么？", None, focus=note["id"]), 409)


def test_save_a_specific_answer_not_last_message(c, monkeypatch):
    calls, _ = stub(monkeypatch)
    b = consent(c)
    post(c, "confirm", b)
    wait(c, b["id"])
    earlier = post(c, "talk", message(example=1))
    different = post(c, "talk", message("测试数据"))
    assert different["paragraph"] == 4
    action = message("记下这条回答", intent="answer", reply_to=earlier["id"])
    saved = post(c, "talk", action)
    assert saved["from_answer"] and saved["note"] == earlier["answer"] and saved["paragraph"] == 3
    post(c, "talk", message("记下这条回答", intent="answer", reply_to=different["id"]), 409)
    post(c, "talk", message("记下这条回答", intent="answer"), 422)
    post(c, "talk", message("记下这条回答", reply_to=earlier["id"]), 422)
    post(
        c,
        "talk",
        message("记下这条回答", PAPERS["anchor"], intent="answer", reply_to=earlier["id"]),
        409,
    )
    c.cookies.clear()
    c.get("/")
    post(c, "talk", action, 404)
    assert len(calls) == 1


def test_project_comparison_only_after_following(c):
    query = "这和我的项目有什么关系？"
    assert "没有确认" in post(c, "talk", message(query, PAPERS["anchor"]))["answer"]
    source(c, "project")
    same = post(c, "talk", message(query, PAPERS["anchor"]))
    assert same["paragraph"] == 1 and "棠页" in same["answer"]
    assert "没有直接提到" in post(c, "talk", message(query))["answer"]
    source(c, "project", "pending")
    assert "没有确认" in post(c, "talk", message(query))["answer"]


def test_same_app_can_supply_multiple_purposes():
    cards = discover([{**e, "app": "豆包"} for e in TRIAL_EVENTS])
    assert [row["kind"] for row in cards] == ["project", "news", "research"]
    assert len({row["key"] for row in cards}) == 3


@pytest.mark.parametrize("ask", ["我想知道这段是什么意思", "请解释一下这段", "这句话啥意思？"])
def test_local_question_can_offer_a_fixed_example_without_a_call(c, monkeypatch, ask):
    calls, probes = stub(monkeypatch)
    r = post(c, "talk", message(ask, paragraph=2))
    assert r["kind"] == "local" and r["suggestion"] == 4 and not r["saved"]
    assert r["quote"] == P.paragraphs[1]
    preview = post(c, "preview", dict(article="memory", choice=r["suggestion"]))
    assert ask not in str(preview["materials"])
    assert not calls and not probes


@pytest.mark.parametrize(
    "command", ["帮我把这段保存到我的笔记里", "给我记个笔记", "我想把这段记下来", "我想记一下这段话"]
)
def test_natural_note_commands(c, command):
    saved = post(c, "talk", message(command, paragraph=2))
    assert saved["note"] == P.paragraphs[1]


def test_detached_and_negative_are_not_misread(c):
    for line in ("可以记录吗？", "我不想记下来", "先别存", "我想问，记录后会怎么样？"):
        assert not post(c, "talk", message(line, paragraph=2))["saved"]
    r = post(c, "talk", message("记下：明天要核对什么？", None))
    assert r["saved"] and r["note"] == "明天要核对什么？"
