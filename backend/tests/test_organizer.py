"""Subscription-only curation, hard source boundaries and persisted recovery. All transports offline."""

import json
import time
from threading import Event

import pytest
from conftest import PREFIX, open_client, sign_in
from library_support import call, consent
from sqlalchemy import select

from app.core.config import OWNER
from app.main import create_app
from app.models.insights import Article, ArticleOrigin
from app.models.library import Entry, Source, now_ms
from app.models.organizer import OrganizerItem, OrganizerRun
from app.repositories.owned import writing
from app.services import library
from app.services.research import Research, digest
from app.tools import providers
from app.tools.daily import Report

SOURCE = "独立实测中，弦音 2.0 在安静环境处理 12 段录音，首字延迟为 220 毫秒。"
Q = "为什么地铁里转写容易丢失人名？"
A = "噪声会掩盖辅音的部分频段，建议在车厢里对照录音进行验证。"


def seed(user, *, owner=OWNER, text=SOURCE, question=False):
    at = now_ms()
    with writing(user.state.db) as db:
        grant = Source(
            owner_id=owner,
            kind="orca_export" if question else "grok_daily",
            label="虚构资料",
            identity=digest(owner, text, question),
        )
        db.add(grant)
        db.flush()
        if question:
            library.put_research(
                db, owner, grant, Research("u", "q", Q, text, "" if text else "no_answer", at)
            )
            row = db.scalar(select(Entry).where(Entry.owner_id == owner, Entry.title == Q))
            return {"id": row.id, "source": "research", "version": row.version}
        body = (
            "# 今日 AI 日报\n- 【独立评测】弦音 2.0 测试｜"
            + text
            + "｜任务：转写｜条件：同一手机｜结果：延迟下降｜https://test.example/one"
        )
        library.put_daily(db, owner, grant, Report("t", "今日 AI 日报", body, at), at)
        row = db.scalar(select(Article).where(Article.owner_id == owner))
        return {"id": row.id, "source": "article", "version": row.version}


def before(user, *items, status=200, **kw):
    return call(user, "organizer/preview", "POST", status, items=list(items), **kw)


def send(user, run, status=202, **kw):
    return call(
        user,
        "organizer/" + run["id"] + "/confirm",
        "POST",
        status,
        **{"revision": run["revision"], "confirm": True, **kw},
    )


def result(user, run):
    until = time.monotonic() + 6
    while time.monotonic() < until:
        job = call(user, "organizer/" + run["id"])
        if job["state"] not in ("queued", "running"):
            return job
        time.sleep(0.01)
    pytest.fail("worker timed out")


def response(req, cfg, usage, **kw):
    usage.attempted = True
    usage.input_tokens, usage.output_tokens = 127, 81
    items = [
        dict(
            ref=m.ref,
            lens="benchmark" if m.category == "public" else "research",
            theme="转写",
            headline="实测的场景范围",
            summary=m.text,
            why="可作为复测对照。",
            check="准备更多环境的样本。",
            quote=m.text[:13],
        )
        for m in req.materials
    ]
    return providers.Reply(json.dumps({"items": items}, ensure_ascii=False), usage)


def test_owner_confirmation_exact_materials_and_one_shot(user, monkeypatch):
    sent = []

    def model(req, cfg, usage, **options):
        assert isinstance(req, providers.SubscriptionBatch)
        assert "拾知" in options["instruction"] and options["output_schema"] != providers.SCHEMA
        sent.append(req)
        return response(req, cfg, usage)

    monkeypatch.setattr(providers, "chatgpt", model)
    article = seed(user)
    research = seed(user, text=A, question=True)
    call(user, "organizer/preview", "POST", 422, items=[])
    before(user, article, article, status=422)
    before(user, article, status=422, provider="api")
    before(user, {**article, "text": "任意文本"}, status=422)
    before(user, {**article, "version": 2}, status=409)
    run = before(user, article, research)
    assert before(user, research, article) == run
    assert not sent and run["can_confirm"] and run["provider"] == "chatgpt"
    assert run["materials"] == [
        dict(ref="N1", category="public", text=SOURCE),
        dict(ref="R2", category="research", text=A),
    ]
    send(user, run, 422, confirm=1)
    send(user, run, 422, accept_metered=True)
    send(user, run, 409, revision="incorrect")
    assert not sent
    send(user, run)
    done = result(user, run)
    assert done["state"] == "done" and done["approved_at"] and done["usage"]["structure"] == "valid"
    assert before(user, article, research) == done
    send(user, run, 409)
    for _ in range(3):
        home = call(user, "home")
        assert home["prepared"] == 2 and home["daily"][0]["summary"] == SOURCE
    assert len(sent) == 1 and not user.calls
    assert [m.text for m in sent[0].materials] == [SOURCE, A]


def test_unauthenticated_and_cross_owner(context):
    location = PREFIX + "organizer/preview"
    assert context.client.get(PREFIX + "home").status_code == 401
    assert context.client.post(location, json={"items": []}).status_code == 401
    sign_in(context.client)
    other = seed(context, owner="another")
    before(context, other, status=404)
    assert not call(context, "home")["daily"]
    item = seed(context)
    run = before(context, item)
    with writing(context.state.db) as db:
        db.get(OrganizerRun, run["id"]).owner_id = "another"
    call(context, "organizer/" + run["id"], status=404)
    send(context, run, 404)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "正在为你核对。",
        "资料仅限内部，请不要外传。",
        "资料可参考 https://example.org/abc",
        "很长的片段" * 102,
        "这份材料记录了客户的收货人信息。",
    ],
)
def test_no_dispatch_for_unsupported_excerpt(user, text):
    pick = seed(user, text=text, question=True)
    before(user, pick, status=422)
    assert not user.calls and user.accounts.calls == 0


def test_disabled_subscription_no_paid_fallback(user, monkeypatch):
    user.accounts.current.chatgpt.state = "exhausted"
    monkeypatch.setattr(providers, "chatgpt", lambda *_a, **_k: pytest.fail("no call permitted"))
    run = before(user, seed(user))
    assert not run["can_confirm"] and run["state"] == "fallback"
    send(user, run, 409)
    assert not user.calls and call(user, "home")["daily"][0]["summary"] == SOURCE


@pytest.mark.parametrize(
    "failure",
    [
        "missing",
        "unknown",
        "repeated",
        "new_digits",
        "link",
        "invented",
        "extra",
        "timeout",
        "init",
        "bad_kind",
        "bad_schema",
        "tool",
        "unavailable",
        "quota",
    ],
)
def test_abstain_on_bad_response(user, monkeypatch, failure):
    def bad(req, cfg, usage, **kwargs):
        if failure == "timeout":
            raise TimeoutError()
        if failure == "init":
            raise RuntimeError("never expose this exception text")
        if failure in ("tool", "unavailable", "quota"):
            raise providers.ProviderError(
                {"tool": "forbidden_action", "unavailable": "unavailable", "quota": "limit"}[failure]
            )
        r = response(req, cfg, usage)
        note = json.loads(r.text)["items"][0]
        if failure == "missing":
            r.text = '{"items":[]}'
        elif failure == "repeated":
            r.text = json.dumps({"items": [note, note]})
        elif failure == "bad_schema":
            r.text = '{"items":[],"items":[]}'
        else:
            note.update(
                {
                    "unknown": {"ref": "N9"},
                    "new_digits": {"summary": "延迟仅为 90 毫秒。"},
                    "link": {"why": "https://example.org"},
                    "invented": {"quote": "原文中没有这段"},
                    "extra": {"tools": ["execute"]},
                    "bad_kind": {"lens": "research"},
                }[failure]
            )
            r.text = json.dumps({"items": [note]})
        return r

    monkeypatch.setattr(providers, "chatgpt", bad)
    run = before(user, seed(user))
    send(user, run)
    final = result(user, run)
    assert final["state"] == "fallback" and not final["summary"] and final["error"]
    assert "never expose" not in str(final)
    assert call(user, "home")["prepared"] == 0
    assert not user.calls


def test_expired_and_updated_preview_never_send(user, monkeypatch):
    monkeypatch.setattr(providers, "chatgpt", lambda *_a, **_k: pytest.fail("never dispatch"))
    pick = seed(user, text=A, question=True)
    run = before(user, pick)
    with writing(user.state.db) as db:
        db.get(OrganizerRun, run["id"]).created_at -= 31 * 60 * 1000
    send(user, run, 409)
    fresh = before(user, pick)
    assert fresh["id"] != run["id"]
    call(
        user,
        "library/" + pick["id"],
        "PATCH",
        **consent(pick),
        body="修订后的结论，不能沿用之前的那次预览。",
    )
    send(user, fresh, 409)
    assert not call(user, "organizer/" + fresh["id"])["materials"]


def test_remove_during_request_is_not_resurrected(user, monkeypatch):
    entered, finish = Event(), Event()

    def slow(*args, **kwargs):
        entered.set()
        assert finish.wait(4)
        return response(*args, **kwargs)

    monkeypatch.setattr(providers, "chatgpt", slow)
    pick = seed(user)
    run = before(user, pick)
    send(user, run)
    assert entered.wait(4)
    try:
        send(user, run, 409)
        call(user, "news/" + pick["id"], "DELETE", **consent(pick))
    finally:
        finish.set()
    state = result(user, run)
    assert state["state"] == "fallback" and not state["materials"]
    with user.state.db() as db:
        assert not db.scalar(select(OrganizerItem))
    assert not call(user, "home")["daily"]


def test_corrected_source_drops_old_note(user, monkeypatch):
    monkeypatch.setattr(providers, "chatgpt", response)
    pick = seed(user)
    run = before(user, pick)
    send(user, run)
    assert result(user, run)["state"] == "done"
    with writing(user.state.db) as db:
        db.scalar(select(ArticleOrigin)).current = False
    assert not call(user, "home")["daily"]
    view = call(user, "organizer/" + run["id"])
    assert view["state"] == "fallback" and not view["summary"]


def test_interrupted_organizer_recovers_without_resend(paths, monkeypatch):
    monkeypatch.setattr(providers, "chatgpt", lambda *_a, **_k: pytest.fail("never replay"))
    with open_client(create_app(paths)) as client:
        with writing(client.app.state.db) as db:
            row = OrganizerRun(
                owner_id=OWNER,
                batch=digest("test"),
                revision="f" * 32,
                config_revision="offline",
                model="local",
                prompt="organizer.v1",
                size=1,
                state="running",
            )
            db.add(row)
    with open_client(create_app(paths)) as client, client.app.state.db() as db:
        after = db.get(OrganizerRun, row.id)
        assert after.state == "fallback" and after.error == "interrupted" and after.finished_at


def test_partial_lead_caps_at_real_sentence_and_includes_subject():
    from app.services.organizer import article_material

    article = Article(
        kind="lead",
        title="星图正在部分地区试用新功能",
        excerpt="本周尚未公开测试条件。" + "未完成的句子" * 65 + "…",
    )
    text = article_material(article)
    assert text == article.title + " 本周尚未公开测试条件。"
    assert len(text) <= 400


def test_fragment_cannot_be_sent_as_a_complete_lead():
    from app.core.errors import AppError
    from app.services.organizer import article_material

    row = Article(kind="lead", title="新消息", excerpt="只有半句的资讯…")
    with pytest.raises(AppError, match="partial_item"):
        article_material(row)
