"""Desktop policy and its three reader projections, without a phone, pairing or credentials."""

from contextlib import contextmanager
from datetime import datetime
from itertools import product
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from library_support import call, consent, project, upload
from sqlalchemy import select
from test_organizer import SOURCE, seed
from test_reading_index import describe, timeline

from app.api import briefs as brief_api
from app.api import library as library_api
from app.api import phone_scope as scope_api
from app.api import reading_index as index_api
from app.core.config import OWNER
from app.core.web import handle_errors
from app.main import LocalOnly
from app.models import library
from app.models.briefs import PairGrant, Phone
from app.models.phone_scope import PhoneScope, PhoneSummary
from app.models.tables import BrowserSession
from app.repositories import sessions
from app.repositories.database import database
from app.repositories.owned import writing
from app.schemas.briefs import Query
from app.services import briefs, phone_feed, phone_projection, phone_scope, phones
from app.services.research import SHANGHAI

NOW = int(datetime(2026, 12, 27, 16, 30, tzinfo=SHANGHAI).timestamp() * 1000)
A, B = "a" * 32, "b" * 32
PRIVATE = "虚构的松岭观察站将原件保存在南侧资料柜。"
NOTE = "本轮样本已核对。"
ACTION = "本周完成了第一轮访谈。"
CARD = {
    "alias": "访问观察",
    "stage": "",
    "updated": "",
    "latest": "已确认下一轮时间。",
    "next": "",
    "due": "2027-01-04",
    "history": [],
}


@contextmanager
def desktop(folder):
    """Run only the desk routers. The synthetic identity is valid only in this temp database."""
    with database(folder) as factory, pytest.MonkeyPatch.context() as patch:

        def synthetic_owner(db, token, invite):
            assert db.get_bind() is factory.kw["bind"] and token is None and not invite
            return OWNER

        patch.setattr(sessions, "active_owner", synthetic_owner)
        patch.setattr(library, "time", SimpleNamespace(time_ns=lambda: NOW * 1_000_000))
        app = FastAPI()
        app.state.db = factory
        app.state.config = SimpleNamespace(read=lambda: SimpleNamespace(invite="", api_key=""))
        app.state.demonstration = False
        app.state.scheduler = SimpleNamespace(clock=library.now_ms)
        app.state.endpoint = None
        app.add_middleware(LocalOnly)
        handle_errors(app)
        for api in (scope_api, brief_api, library_api, index_api):
            app.include_router(api.router)
        with TestClient(
            app,
            base_url="http://localhost",
            client=("127.0.0.1", 42010),
            headers={"X-Shizhi-Action": "1"},
        ) as client:
            yield SimpleNamespace(client=client, state=app.state)
        with factory() as db:
            assert db.scalar(select(PairGrant)) is None
            assert db.scalar(select(BrowserSession)) is None
            assert all(phone.sealed is None for phone in db.scalars(select(Phone)))


def populate(t):
    with writing(t.state.db) as db:
        for key, name in [(A, "虚构甲机"), (B, "虚构乙机")]:
            db.add(Phone(id=key, label=name, owner_id=OWNER, sealed=None, expires_at=NOW + 86400000))
            db.flush()
            db.add(PhoneScope(phone_id=key, owner_id=OWNER))
    seed(t)
    t.entry = upload(t, "松岭原始记录.md", PRIVATE)["entry"]
    t.first = project(t, "私有样本计划", stage="等待内部批准", next_step="仅甲组复查", risk="场次不足")
    t.second = project(t, "内部原型安排", next_step="私下复核", due="2031-06-19")


@pytest.fixture
def desk(tmp_path):
    with desktop(tmp_path) as t:
        populate(t)
        yield t


def route(key):
    return f"phones/{key}/scope"


def enable(t, key, news=True, research=True, projects=True):
    path = route(key)
    return call(
        t, path, "PUT", **consent(call(t, path)), public_news=news, research=research, projects=projects
    )


def draft(t, key, item, text, kind="research"):
    return dict(
        version=call(t, route(key))["version"],
        source_id=item["id"],
        source_version=item["version"],
        kind=kind,
        summary=text,
    )


def progress(t, key, card=CARD):
    page = timeline(t, t.second)
    row = page["project"]
    return dict(
        version=call(t, route(key))["version"],
        source_id=row["id"],
        source_version=row["version"],
        intro_version=row["intro_version"],
        scope_versions=page["scope_versions"],
        progress=card,
    )


def review(t, key, data, status=200):
    path = route(key) + ("/progress" if "progress" in data else "/summaries")
    return call(t, path + "/preview", "POST", status, **data)


def confirm(t, key, data, preview, status=200):
    path = route(key) + ("/progress" if "progress" in data else "/summaries")
    return call(t, path, "POST", status, **data, preview_id=preview["preview_id"], confirm=True)


def approve(t, key, data):
    before = call(t, route(key))
    preview = review(t, key, data)
    field = "progress" if "progress" in data else "summary"
    assert preview[field] == data[field]
    assert call(t, route(key)) == before
    return confirm(t, key, data, preview)


def projected(t, key):
    with phones.snapshot(t.state.db) as db:
        phone = db.scalar(phones.device_query(key).where(Phone.expires_at > NOW))
        assert phone and phone.sealed is None
        scope = phone_scope.resolve(db, phone)
        assert not scope.legacy
        page = phone_projection.project(briefs.reading(db, OWNER, now=NOW), scope)
        feed = phone_feed.feed(db, OWNER, Query(), NOW, scope)
        cards = phone_scope.project_page(scope).model_dump(mode="json", exclude_none=True)
        assert (
            set(cards) == {"schema_version", "items"} and cards["schema_version"] == "phone.projects.v1"
        )
        return page, feed, cards["items"]


def check_views(t, key, *, news=True, note=None, action=None, cards=None):
    page, feed, actual = projected(t, key)
    assert [row.excerpt for row in page.news] == ([SOURCE] if news else [])
    assert [row.excerpt for row in page.items] == ([note] if note else [])
    assert [row.stage for row in page.actions] == ([action] if action else [])
    assert all(
        row.name == "项目摘要" and not (row.next_step or row.due or row.risk) for row in page.actions
    )
    assert all(row.title == "研究摘要" and row.sources == [] for row in page.items)
    assert all(not (row.method or row.step or row.received_at) for row in page.news)
    assert actual == (cards or [])
    allowed = [(SOURCE, "tech")] if news else []
    if note:
        allowed.append((note, "research"))
    if action:
        allowed.append((action, "product"))
    assert sorted((i.story.excerpt, i.section) for i in feed.items) == sorted(allowed)
    assert all(i.time_info.basis == "confirmed" for i in feed.items if i.section != "tech")
    assert not feed.next_page
    wire = page.model_dump_json() + feed.model_dump_json() + str(actual)
    for hidden in (
        A,
        B,
        PRIVATE,
        "松岭原始记录",
        "私有样本计划",
        "等待内部批准",
        "仅甲组复查",
        "场次不足",
        "内部原型安排",
        "私下复核",
        "2031-06-19",
        "source_id",
        "source_version",
        "preview_id",
        "intro_version",
        "虚构甲机",
        "虚构乙机",
    ):
        assert hidden not in wire


@pytest.mark.parametrize(("news", "research", "projects"), list(product((False, True), repeat=3)))
def test_each_combination_requires_separate_approvals(desk, news, research, projects):
    t = desk
    phones_view = call(t, "phones")
    assert phones_view["mode"] == "disabled" and phones_view["grant"] is phones_view["url"] is None
    raw = call(t, "briefs")
    assert PRIVATE in str(raw) and "仅甲组复查" in str(raw) and "2031-06-19" in str(raw)
    initial = call(t, route(A))
    assert initial["public_news"] and not any(
        initial[k] for k in ("research", "projects", "legacy", "summaries")
    )
    check_views(t, A)
    enable(t, A, news, research, projects)
    check_views(t, A, news=news)
    proposal = draft(t, A, t.entry, NOTE)
    if research:
        approve(t, A, proposal)
    else:
        review(t, A, proposal, 409)
    plain = draft(t, A, t.first, ACTION, "projects")
    if projects:
        approve(t, A, plain)
        approve(t, A, progress(t, A))
    else:
        review(t, A, plain, 409)
        review(t, A, progress(t, A), 409)
    check_views(
        t,
        A,
        news=news,
        note=NOTE if research else None,
        action=ACTION if projects else None,
        cards=[CARD] if projects else [],
    )
    assert call(t, route(B)) == initial
    check_views(t, B)


def test_two_devices_cannot_swap_previews_or_remove_each_others_slots(desk):
    t = desk
    for key in (A, B):
        enable(t, key)
    note = draft(t, A, t.entry, NOTE)
    preview = review(t, A, note)
    assert note["version"] == call(t, route(B))["version"]
    confirm(t, B, note, preview, 409)
    confirm(t, A, dict(note, summary="尚未预览的新文字。"), preview, 409)
    call(t, route(A) + "/summaries", "POST", 422, **note, preview_id=preview["preview_id"])
    check_views(t, A)
    check_views(t, B)
    approved = confirm(t, A, note, preview)
    confirm(t, A, note, preview, 409)
    other = "第二轮观察尚待核实。"
    approve(t, B, draft(t, B, t.entry, other))
    proposal = progress(t, A)
    review_a = review(t, A, proposal)
    assert proposal["version"] == call(t, route(B))["version"]
    assert not review_a["replaces"]
    confirm(t, B, proposal, review_a, 409)
    changed = dict(proposal, progress=dict(CARD, due="2027-01-05"))
    confirm(t, A, changed, review_a, 409)
    call(t, route(A) + "/progress", "POST", 422, **proposal, confirm=True)
    call(t, route(A) + "/progress", "POST", 422, **proposal, preview_id=review_a["preview_id"])
    assert not call(t, route(A) + "/progress")["items"]
    saved = confirm(t, A, proposal, review_a)
    confirm(t, A, proposal, review_a, 409)
    unsigned_date = dict(CARD, due="", stage="准备中", history=[["12 月 27 日", "确认样本。"]])
    b_saved = approve(t, B, progress(t, B, unsigned_date))
    assert saved["version"] == b_saved["version"]
    for slot in (approved["summaries"][0], saved["items"][0]):
        call(t, route(B) + "/summaries/" + slot["id"], "DELETE", 404, **consent(b_saved))
    check_views(t, A, note=NOTE, cards=[CARD])
    check_views(t, B, note=other, cards=[unsigned_date])
    call(t, "phones/" + A, "DELETE", confirm=True)
    for suffix in ("", "/progress"):
        call(t, route(A) + suffix, status=409)
    review(t, A, note, 409)
    review(t, A, proposal, 409)
    with t.state.db() as db:
        assert db.scalar(phones.device_query(A)) is None
        assert db.scalar(select(PhoneSummary).filter_by(phone_id=A)) is None
    check_views(t, B, note=other, cards=[unsigned_date])


def test_replacement_withdrawal_and_reopening_after_restart(tmp_path):
    with desktop(tmp_path) as t:
        populate(t)
        enable(t, A, news=False)
        approve(t, A, draft(t, A, t.entry, NOTE))
        approve(t, A, progress(t, A))
        next_card = dict(CARD, due="", updated="2026-12-27T16:28", stage="复审", next="再核对一轮。")
        update = progress(t, A, next_card)
        pending = review(t, A, update)
        assert pending["replaces"]
        check_views(t, A, news=False, note=NOTE, cards=[CARD])
        replacement = confirm(t, A, update, pending)
        assert len(replacement["items"]) == 1
        note = draft(t, A, t.entry, "已核对补充项。")
        next_note = review(t, A, note)
        assert next_note["replaces"]
        retained = confirm(t, A, note, next_note)
        assert len(retained["summaries"]) == 1
        assert call(t, "projects/" + t.second["id"])["due"] == "2031-06-19"
    with desktop(tmp_path) as t:
        assert call(t, route(A)) == retained
        check_views(t, A, news=False, note=note["summary"], cards=[next_card])
        progress_slot = replacement["items"][0]["id"]
        removed = call(t, route(A) + "/summaries/" + progress_slot, "DELETE", **consent(retained))
        check_views(t, A, news=False, note=note["summary"])
        confirm(t, A, update, pending, 409)
        slot = retained["summaries"][0]["id"]
        call(t, route(A) + "/summaries/" + slot, "DELETE", 409, **consent(retained))
        call(t, route(A) + "/summaries/" + slot, "DELETE", **consent(removed))
        check_views(t, A, news=False)
    with desktop(tmp_path) as t:
        check_views(t, A, news=False)
        check_views(t, B)


def test_changing_a_source_or_project_invalidates_only_its_authorizations(desk):
    t = desk
    for key in (A, B):
        enable(t, key)
        approve(t, key, draft(t, key, t.entry, NOTE))
        approve(t, key, draft(t, key, t.first, ACTION, "projects"))
        approve(t, key, progress(t, key))
    old_note = draft(t, A, t.entry, "新增的核对意见。")
    old_preview = review(t, A, old_note)
    call(t, "library/" + t.entry["id"], "PATCH", **consent(t.entry), body="虚构的松岭观察已订正。")
    confirm(t, A, old_note, old_preview, 409)
    for key in (A, B):
        check_views(t, key, action=ACTION, cards=[CARD])
        assert [row["kind"] for row in call(t, route(key))["summaries"]] == ["projects"]
    changed = progress(t, A, dict(CARD, due="2027-01-06"))
    old_progress = review(t, A, changed)
    updated = call(
        t, "projects/" + t.second["id"], "PATCH", **consent(t.second), progress={"due": "2032-01-01"}
    )
    confirm(t, A, changed, old_progress, 409)
    for key in (A, B):
        check_views(t, key, action=ACTION)
        assert call(t, route(key) + "/progress")["items"] == []
    approve(t, A, progress(t, A))
    describe(t, t.second, "本周新增了现场回访计划。", code=409)
    check_views(t, A, action=ACTION, cards=[CARD])
    describe(t, updated, "本周新增了现场回访计划。")
    check_views(t, A, action=ACTION)
    call(t, "projects/" + t.first["id"], "PATCH", **consent(t.first), state="paused")
    for key in (A, B):
        check_views(t, key)
        assert not call(t, route(key))["summaries"]


def test_disabling_then_reopening_does_not_restore_approvals_or_pending_previews(desk):
    t = desk
    enable(t, A)
    approve(t, A, draft(t, A, t.entry, NOTE))
    approve(t, A, draft(t, A, t.first, ACTION, "projects"))
    approve(t, A, progress(t, A))
    proposal = progress(t, A, dict(CARD, due=""))
    pending = review(t, A, proposal)
    enable(t, A, projects=False)
    check_views(t, A, note=NOTE)
    enable(t, A)
    confirm(t, A, proposal, pending, 409)
    confirm(t, A, progress(t, A, dict(CARD, due="")), pending, 409)
    check_views(t, A, note=NOTE)
    enable(t, A, research=False)
    enable(t, A)
    check_views(t, A)
    with t.state.db() as db:
        assert db.scalar(select(PhoneSummary).filter_by(phone_id=A)) is None


def test_unreviewed_originals_and_unexpected_fields_are_rejected(desk):
    t = desk
    initial = enable(t, A)
    raw = draft(t, A, t.entry, PRIVATE)
    assert review(t, A, raw, 422)["error"]["code"] == "summary_unsafe"
    call(t, route(A) + "/summaries", "POST", 422, **raw, confirm=True)
    for edit in (
        {"alias": t.second["name"]},
        {"next": t.second["next_step"]},
        {"history": [["12 月 27 日", "https://example.test/unapproved"]]},
        {"source_id": t.second["id"]},
        {"due": "2027-02-29"},
    ):
        review(t, A, progress(t, A, CARD | edit), 422)
    assert call(t, route(A)) == initial
    check_views(t, A)


def test_legacy_issue_may_include_action_items_without_granting_structured_progress(desk):
    t = desk
    with writing(t.state.db) as db:
        row = db.get(PhoneScope, A)
        row.legacy = True
    assert call(t, route(A))["legacy"]
    review(t, A, progress(t, A), 409)
    with phones.snapshot(t.state.db) as db:
        scope = phone_scope.resolve(db, db.get(Phone, A))
        issue = briefs.reading(db, OWNER, now=NOW)
        assert any(x.next_step == "仅甲组复查" for x in issue.actions)
        feed = phone_feed.feed(db, OWNER, Query(), NOW, scope)
        assert PRIVATE in feed.model_dump_json()
        assert not phone_scope.project_page(scope).items
    narrowed = enable(t, A, research=False, projects=False)
    assert not narrowed["legacy"]
    check_views(t, A)


def test_replacing_a_progress_card_with_text_requires_preview_and_removes_old_fields(desk):
    t = desk
    enable(t, A, news=False)
    approve(t, A, progress(t, A))
    data = draft(t, A, t.second, ACTION, "projects")
    preview = review(t, A, data)
    assert preview["replaces"]
    call(t, route(A) + "/summaries", "POST", 409, **data, confirm=True)
    check_views(t, A, news=False, cards=[CARD])
    confirm(t, A, data, preview)
    check_views(t, A, news=False, action=ACTION)
    assert not call(t, route(A) + "/progress")["items"]
    replacement = progress(t, A, dict(CARD, due="", next="核实范围。"))
    preview = review(t, A, replacement)
    assert preview["replaces"]
    check_views(t, A, news=False, action=ACTION)
    confirm(t, A, replacement, preview)
    check_views(t, A, news=False, cards=[replacement["progress"]])
    assert not call(t, route(A))["summaries"]


def test_expired_device_cannot_review_or_confirm_pending_material(desk):
    t = desk
    enable(t, A)
    proposal = progress(t, A)
    preview = review(t, A, proposal)
    with writing(t.state.db) as db:
        db.get(Phone, A).expires_at = NOW
    assert any(row["id"] == A and row["state"] == "expired" for row in call(t, "phones")["devices"])
    for suffix in ("", "/progress"):
        call(t, route(A) + suffix, status=409)
    review(t, A, proposal, 409)
    confirm(t, A, proposal, preview, 409)
    with t.state.db() as db:
        assert db.scalar(phones.device_query(A).where(Phone.expires_at > NOW)) is None
        assert db.scalar(select(PhoneSummary).filter_by(phone_id=A)) is None
    check_views(t, B)


def test_different_owners_device_not_listed_or_editable(desk):
    t = desk
    with writing(t.state.db) as db:
        db.get(Phone, B).owner_id = "another-fixture"
        db.get(PhoneScope, B).owner_id = "another-fixture"
    assert [row["id"] for row in call(t, "phones")["devices"]] == [A]
    for suffix in ("", "/progress"):
        call(t, route(B) + suffix, status=404)
    call(
        t, route(B), "PUT", 404, version=1, confirm=True, public_news=True, research=True, projects=True
    )
    call(t, "phones/" + B, "DELETE", 404, confirm=True)
    with t.state.db() as db:
        assert db.get(Phone, B).revoked_at is None
        assert db.get(PhoneScope, B).version == 1
    check_views(t, A)
