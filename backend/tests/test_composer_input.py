"""One-click companion data contracts. All content and transports are isolated fixtures."""

import base64
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import uuid4

import pytest
from conftest import ORIGIN, PREFIX, FakeAccounts, open_client, save, sign_in
from library_support import call, consent, project
from sqlalchemy import select
from test_companion import QUOTE, positions
from test_companion_model import stub
from test_documents import docx_data, pdf_data
from test_library_ask import QUESTION, A, B
from test_library_ask import add as samples
from test_metered_controls import change
from test_skill_drafts import FIELDS, add, builtin, toggle

from app.main import create_app
from app.models.tables import Audit
from app.repositories.owned import snapshot
from app.services import composer, library_ask
from app.tools.accounts import check_dispatch
from app.tools.providers import ComposerBatch, Reply

BASE = "reading/companion/input"
ARTICLE = "虚构公开项目星桥完成测试，最终延迟为42毫秒。"
ASK = "星桥最终延迟是多少？"
GOOD = {"answer": "延迟为42毫秒。", "citations": [{"ref": "E1", "quote": ARTICLE}]}


@pytest.fixture
def u(user):
    user.client.headers["origin"] = ORIGIN
    return user


def make(u, provider="local", **kwargs):
    return dict(revision=call(u, BASE)["revision"], provider=provider, question=ASK) | kwargs


def upload(u, text=ARTICLE, name="fixture.md", status=200):
    raw = text.encode() if isinstance(text, str) else text
    return call(
        u, BASE + "/file", "POST", status, filename=name, content=base64.b64encode(raw).decode("ascii")
    )


def preview(u, draft, status=200):
    return call(u, BASE + "/preview", "POST", status, **draft)


def envelope(draft, plan):
    return dict(
        draft=draft,
        confirm=True,
        accept_metered=plan["destination"]["metered"],
        public_only=draft["provider"] != "local",
        **{k: plan[k] for k in ("id", "binding", "expires_at")},
    )


def submit(u, prop, status=200):
    return call(u, BASE + "/send", "POST", status, **prop)


def ask(u, **options):
    d = make(u, **options)
    return submit(u, envelope(d, preview(u, d)))


def select_skill(u, key):
    row = builtin(u, key)
    return {"skill": row["skill"], "version": row["version"]}


def test_catalog_does_not_start_a_provider_or_change_saved_preferences(u):
    initial = call(u, "settings")
    data = call(u, BASE)
    assert not u.accounts.calls and not u.calls
    options = {m["provider"]: m for m in data["models"]}
    assert set(options) == {"api", "local", "chatgpt", "deepseek"}
    assert options["local"]["ready"] and options["chatgpt"]["ready"]
    assert not options["api"]["ready"] and not options["deepseek"]["ready"]
    assert len(data["skills"]) == 6 and not any(s["enabled"] for s in data["skills"])
    assert call(u, BASE + "/pins") == call(u, BASE + "/projects") == dict(items=[], more=False)
    for name in ("api", "deepseek"):
        preview(u, make(u, name), 409)
    assert call(u, "settings") == initial


@pytest.mark.parametrize("path", ["", "/projects", "/pins"])
def test_desktop_only(context, path):
    c = context.client
    assert c.get(PREFIX + BASE + path).status_code == 401
    sign_in(c)
    assert c.get(PREFIX + BASE + path, headers={"origin": "https://other.invalid"}).status_code == 403
    assert c.get(PREFIX + BASE + path, headers={"sec-fetch-site": "cross-site"}).status_code == 403


def test_demo_cannot_access_composer_or_voice(paths):
    with open_client(create_app(paths, demonstration=True, accounts=FakeAccounts())) as c:
        sign_in(c)
        c.headers["origin"] = ORIGIN
        for route in (BASE, BASE + "/projects", BASE + "/pins", "settings/voice/input"):
            assert c.get(PREFIX + route).status_code == 403


@pytest.mark.parametrize("path", ["/preview", "/file", "/remove", "/send"])
def test_post_requires_exact_local_origin(u, path):
    for headers in ({"origin": ""}, {"sec-fetch-site": "cross-site"}, {"X-Shizhi-Action": ""}):
        assert u.client.post(PREFIX + BASE + path, headers=headers, json={}).status_code == 403
    assert not u.calls


@pytest.mark.parametrize(
    ("name", "body"),
    [
        ("../x.txt", "plain"),
        ("bad.sh.txt", "plain"),
        ("secret.env", "plain"),
        ("x.pdf", "plain"),
        ("x.docx", "plain"),
        ("x.txt", b"\x00\x03\x00"),
        ("x.txt", "<html>内容</html>"),
        ("x.txt", "   "),
        ("x.csv", "unapproved"),
        ("x.md", b"\x80\x81\x82"),
    ],
)
def test_ingest_enforces_type_and_no_arbitrary_attachments(u, name, body):
    upload(u, body, name, 422)
    assert not u.state.composer_files.open


def test_file_bound_to_signed_in_session_ttl_and_removal(u):
    file = upload(u)
    old = make(u, attachment=file["id"])
    plan = preview(u, old)
    assert plan["quotes"] == [dict(ref="E1", text=ARTICLE)] and not plan["partial"]
    other = u.client.cookies.get("shizhi_session")
    u.client.cookies.clear()
    sign_in(u.client)
    assert other != u.client.cookies.get("shizhi_session")
    preview(u, old, 409)
    call(u, BASE + "/remove", "POST", id=file["id"], confirm=True)
    assert file["id"] in u.state.composer_files.open
    file2 = upload(u)
    d = make(u, attachment=file2["id"])
    p = preview(u, d)
    u.state.composer_files.open[file2["id"]].deadline = 0
    submit(u, envelope(d, p), 409)
    call(u, BASE + "/remove", "POST", id=file2["id"], confirm=True)
    assert file2["id"] not in u.state.composer_files.open and not u.calls


def test_file_search_uses_long_tail_limits_and_never_imports(u):
    early = "前言，虚构的用户手册介绍工作方法。\n"
    text = early * 4700 + ARTICLE
    file = upload(u, text)
    assert file["size"] > 70000
    response = ask(u, attachment=file["id"])
    assert response["kind"] == "local" and response["partial"] and len(response["quotes"]) == 6
    assert response["quotes"][-1] == dict(ref="E6", text=ARTICLE)
    assert call(u, "library")["total"] == 0
    assert not u.calls


def test_file_count_is_bounded_and_release_or_shutdown_frees_slots(u):
    keys = [upload(u)["id"] for _ in range(16)]
    upload(u, status=429)
    call(u, BASE + "/remove", "POST", id=keys[0], confirm=True)
    assert upload(u)["id"] not in keys
    u.state.composer_files.close()
    assert not u.state.composer_files.open


@pytest.mark.parametrize(
    "key",
    [
        "provider",
        "revision",
        "question",
        "expires_at",
        "id",
        "binding",
        "accept_metered",
        "public_only",
        "file",
    ],
)
def test_no_delivery_after_destination_or_evidence_changes(u, key):
    stub(u, GOOD)
    f = upload(u)
    d = make(u, "chatgpt", attachment=f["id"])
    req = envelope(d, preview(u, d))
    if key in ("revision", "question", "provider"):
        req["draft"][key] = {"revision": "f" * 64, "question": "另一问题", "provider": "local"}[key]
    elif key == "expires_at":
        req[key] -= 1
    elif key == "id":
        req[key] = uuid4().hex
    elif key == "binding":
        req[key] = "f" * 64
    elif key == "file":
        call(u, BASE + "/remove", "POST", confirm=True, id=f["id"])
    else:
        req[key] = not req[key]
    submit(u, req, 409)
    assert not u.calls


def test_exact_attachment_and_skill_only_no_filename_or_other_documents(u):
    upload(u, "未选的文件。")
    ref = select_skill(u, "model-evaluation")
    first = upload(u, name="private-name.md")
    stub(u, GOOD)
    d = make(u, "chatgpt", skill=ref, attachment=first["id"])
    p = preview(u, d)
    assert p["instruction"] and not u.calls
    req = envelope(d, p)
    result = submit(u, req)
    assert result["quotes"] == p["quotes"] and result["kind"] == "grounded"
    submit(u, req, 409)
    [job] = u.calls
    assert isinstance(job, ComposerBatch) and p["instruction"] in job.instruction
    assert [(m.ref, m.text) for m in job.materials] == [("Q", ASK), ("E1", ARTICLE)]
    assert "private-name" not in str(job) and "未选" not in str(job)
    row = next(row for row in call(u, "skills") if row["skill"] == ref["skill"])
    assert row["uses"] == 1
    with snapshot(u.state.db) as db:
        receipts = db.scalars(select(Audit).filter_by(job_id=req["id"])).all()
        assert [(v.action, v.result) for v in receipts] == [
            ("composer_submit", "confirmed"),
            ("composer_submit_finish", "done"),
        ]


def test_available_paid_route_only_after_grant_without_changing_model_settings(u):
    assert save(u).status_code == 200
    preview(u, make(u, "api"), 409)
    before = change(u, call(u, "settings"), True)
    stub(u, {"answer": "暂时无法核实。"})
    d = make(u, "api")
    p = preview(u, d)
    assert p["destination"]["metered"] and p["destination"]["model"] == "unit-test"
    request = envelope(d, p)
    submit(u, dict(request, accept_metered=False), 409)
    result = submit(u, request)
    assert result["kind"] == "general" and result["quotes"] == []
    assert call(u, "settings") == before and len(u.calls) == 1
    p = preview(u, d)
    change(u, before, False)
    submit(u, envelope(d, p), 409)
    assert len(u.calls) == 1


def test_revoke_while_provider_is_running_discards_reply_and_cannot_replay(u):
    change(u, call(u, "settings"), True)
    d = make(u, "chatgpt")

    def reply(*args):
        check_dispatch()
        change(u, call(u, "settings"), False)
        return Reply(json.dumps({"answer": "不应交付的回答"}), args[-1])

    u.state.agent.generate = reply
    payload = envelope(d, preview(u, d))
    assert "不应交付" not in str(submit(u, payload, 409))
    submit(u, payload, 409)


def test_concurrent_duplicate_has_one_dispatch(u):
    entered = Event()
    proceed = Event()
    d = make(u, "chatgpt")
    payload = envelope(d, preview(u, d))

    def once(job, cfg, stats):
        check_dispatch()
        u.calls.append(job)
        entered.set()
        assert proceed.wait(5)
        return Reply(json.dumps({"answer": "一次回答"}), stats)

    u.state.agent.generate = once
    with ThreadPoolExecutor(2) as pool:
        future = pool.submit(submit, u, payload)
        try:
            assert entered.wait(5)
            submit(u, payload, 409)
        finally:
            proceed.set()
        assert future.result(timeout=5)["answer"] == "一次回答"
    assert len(u.calls) == 1


@pytest.mark.parametrize(
    "response",
    [
        {"answer": "仅有摘要", "citations": []},
        {"answer": "延迟为81毫秒。", "citations": GOOD["citations"]},
        {"answer": "延迟为42毫秒。", "citations": [{"ref": "E1", "quote": ARTICLE[:-1]}]},
        {"answer": "延迟为42毫秒。", "citations": [{"ref": "E2", "quote": ARTICLE}]},
        GOOD | {"tool_calls": []},
        "{",
        TimeoutError(),
    ],
)
def test_unverified_response_never_becomes_a_valid_answer(u, response):
    stub(u, response)
    d = make(u, "chatgpt", attachment=upload(u)["id"])
    req = envelope(d, preview(u, d))
    assert submit(u, req, 503)["error"]["code"] == "composer_model_failed"
    submit(u, req, 409)
    assert len(u.calls) == 1


def test_insufficient_evidence_does_not_display_a_fabricated_answer(u):
    stub(u, {"answer": "", "citations": []})
    v = ask(u, provider="chatgpt", attachment=upload(u)["id"])
    assert v["kind"] == "insufficient" and not v["quotes"] and "不足" in v["answer"]


def test_expired_preview_and_local_only_verification(u, monkeypatch):
    d = make(u, "chatgpt")
    p = preview(u, d)
    monkeypatch.setattr(composer, "now_ms", lambda: p["expires_at"])
    submit(u, envelope(d, p), 409)
    assert not u.calls


def test_pin_matches_exact_selection_and_is_rechecked_on_change(u):
    entry, first, _ = positions(u)
    items = call(u, BASE + "/pins")["items"]
    assert len(items) == 2 and {item["label"] for item in items} == {QUOTE}
    selected = {"id": first["pin_id"], "version": first["pin_version"]}
    d = make(u, "chatgpt", pin=selected)
    p = preview(u, d)
    assert p["quotes"] == [dict(ref="E1", text=QUOTE)]
    call(u, "library/" + entry["id"], "PATCH", **consent(entry), body="原资料已改写。")
    submit(u, envelope(d, p), 409)
    assert not u.calls


def test_manual_edit_stays_on_device(u):
    _, first, _ = positions(u, manual=True)
    pin = dict(id=first["pin_id"], version=first["pin_version"])
    preview(u, make(u, "chatgpt", pin=pin), 422)
    assert preview(u, make(u, pin=pin))["quotes"][0]["text"] == QUOTE


def test_project_skill_is_read_only_explicit_and_can_never_add_a_recipient(u):
    p = project(u, "虚构项目", stage="联调", next_step="回归", due="2027-02-10", risk="等待接口")
    project(u, "不在跟进", follow=False)
    [row] = call(u, BASE + "/projects")["items"]
    assert row == dict(id=p["id"], version=p["version"], label=p["name"])
    target = {"id": p["id"], "version": p["version"]}
    sk = select_skill(u, "project-progress")
    preview(u, make(u, "chatgpt", skill=sk, project=target), 409)
    preview(u, make(u, skill=sk), 409)
    preview(u, make(u, project=target), 409)
    preview(u, make(u, project=target, skill=sk, attachment=upload(u)["id"]), 409)
    result = ask(u, project=target, skill=sk)
    assert result["kind"] == "project" and all(
        p[k] in result["answer"] for k in ("stage", "next_step", "due", "risk", "name")
    )
    assert not u.calls and call(u, BASE + "/projects")["items"] == [row]


def test_research_skill_is_local_and_disabled_skill_is_rechecked(u):
    sk = select_skill(u, "research-recall")
    preview(u, make(u, "chatgpt", skill=sk), 409)
    result = ask(u, skill=sk)
    assert result["kind"] == "research" and result["lookup"] and not u.calls
    d = make(u, skill=sk)
    p = preview(u, d)
    builtin(u, "research-recall", False)
    submit(u, envelope(d, p), 409)
    assert not u.calls


@pytest.mark.parametrize("name", ["model-evaluation", "pm-practice", "open-technology", "ai-products"])
def test_specialist_focus_reaches_the_selected_model_only(u, name):
    sk = select_skill(u, name)
    d = make(u, "chatgpt", skill=sk)
    p = preview(u, d)
    stub(u, {"answer": "缺少可靠依据。"})
    result = submit(u, envelope(d, p))
    assert result["kind"] == "general" and p["instruction"] in u.calls[0].instruction
    assert len(u.calls) == 1 and not u.accounts.calls


def test_private_or_nonselected_text_is_not_transmitted(u):
    preview(u, make(u, "chatgpt", question="这是不可外发的内容"), 422)
    d = make(u, "chatgpt", attachment=upload(u, "仅限内部资料。")["id"])
    preview(u, d, 422)
    assert not u.calls


def test_custom_skill_selection_and_revocation_are_bound_to_its_generation(u):
    name = "model-evaluation"
    builtin(u, name)
    row = toggle(u, add(u, name))
    [card] = [c for c in call(u, BASE)["skills"] if c["draft_id"]]
    assert card["name"] == FIELDS["name"] and "constraints" not in card
    sk = {k: card[k] for k in ("skill", "version", "draft_id", "draft_version")}
    d = make(u, "chatgpt", skill=sk)
    p = preview(u, d)
    assert all(FIELDS[k] in p["instruction"] for k in ("question", "constraints", "report_format"))
    toggle(u, row, False)
    submit(u, envelope(d, p), 409)
    assert not u.calls


def test_custom_local_question_must_match_and_all_citations_resolve(u):
    samples(u, A, B)
    name = "research-recall"
    builtin(u, name)
    toggle(u, add(u, name, question=QUESTION))
    [card] = [c for c in call(u, BASE)["skills"] if c["draft_id"]]
    assert card["fixed_question"] == QUESTION
    sk = {k: card[k] for k in ("skill", "version", "draft_id", "draft_version")}
    preview(u, make(u, skill=sk), 409)
    response = ask(u, skill=sk, question=QUESTION)
    assert sorted(i["quote"] for i in response["lookup"]["items"]) == sorted([A, B])
    for item in response["lookup"]["items"]:
        reply = call(u, "library/ask/reference", "POST", **item)
        assert reply["body"][item["start"] : item["end"]] == item["quote"]


def test_local_result_cannot_outlive_source_even_while_returning(u, monkeypatch):
    samples(u, A, B)
    sk = select_skill(u, "research-recall")
    query = make(u, skill=sk, question=QUESTION)
    old = library_ask.ask

    def changed(*args):
        answer = old(*args)
        row = answer.items[0]
        call(u, "library/" + row.id, "PATCH", confirm=True, version=row.version, body="已更新。")
        return answer

    monkeypatch.setattr(library_ask, "ask", changed)
    submit(u, envelope(query, preview(u, query)), 409)
    assert next(c for c in call(u, "skills") if c["skill"] == sk["skill"])["uses"] == 0


def test_upload_filters_the_current_secret_before_creating_a_handle(u):
    sample = "unfamiliar-fixture-format"
    assert save(u, api_key=sample).status_code == 200
    upload(u, sample, status=422)
    upload(u, name=f"{sample}.md", status=422)
    assert not u.state.composer_files.open


@pytest.mark.parametrize(
    ("name", "fixture", "expected"),
    [("report.pdf", pdf_data, "Sample research report"), ("访谈.docx", docx_data, "样本 | 15 条")],
)
def test_actual_binary_document_extraction_stays_temporary(u, name, fixture, expected):
    card = upload(u, fixture(), name)
    response = ask(u, attachment=card["id"])
    assert any(expected in item["text"] for item in response["quotes"])
    assert call(u, "library")["total"] == 0 and not u.calls
