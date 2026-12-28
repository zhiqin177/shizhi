"""Synthetic owner transactions only. No sockets, pairing, accounts or external content."""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from library_support import call, consent, project
from sqlalchemy import select
from test_final_device_policy import CARD, NOW, PRIVATE, A, B, desktop, enable, populate, route
from test_final_news_original import receive
from test_final_phone_delivery import BODY, FINISH, FIRST, GAP, LONG, LONG_TEXT

from app.core.config import OWNER
from app.models.briefs import Phone
from app.models.library import Entry, Project
from app.models.phone_scope import PhoneScope
from app.reader import reader_app
from app.repositories.owned import writing


@pytest.fixture
def desk(tmp_path):
    with desktop(tmp_path) as t:
        populate(t)
        receive(t, BODY)
        yield t


def candidates(t, key, kind, status=200, **kwargs):
    version = call(t, route(key))["version"]
    return call(t, route(key) + "/candidates", "POST", status, version=version, kind=kind, **kwargs)


def original(t, key=A):
    page = candidates(t, key, "public_news", query=LONG)
    [item] = page["items"]
    return dict(version=page["version"], article_id=item["id"], article_version=item["version"])


def test_management_paths_do_not_exist_on_read_only_app(desk):
    origin = "http://localhost"
    endpoint = SimpleNamespace(mode="preview", origin=origin)
    phone = reader_app(desk.state.db, endpoint, lambda: NOW)
    path = "/api/v1/" + route(A)
    with TestClient(
        phone,
        base_url=origin,
        client=("127.0.0.1", 41000),
        headers={"origin": origin, "X-Shizhi-Action": "1"},
    ) as wire:
        assert wire.get(path + "/copies").status_code == 404
        for part in (
            "candidates",
            "summaries/confirm",
            "progress/versions",
            "progress",
            "copies/preview",
            "copies",
        ):
            assert wire.post(path + "/" + part, json={}).status_code == 404
        assert wire.put(path + "/setting", json={}).status_code == 405
        assert wire.delete(path + "/copies/" + B).status_code == 405
    assert call(desk, route(A))["version"] == 1


def test_article_approval_and_revocation_are_isolated_by_device_after_restart(tmp_path):
    with desktop(tmp_path) as t:
        populate(t)
        receive(t, BODY)
        data = original(t)
        path = route(A) + "/copies"
        card = call(t, path + "/preview", "POST", **data)
        result = call(t, path, "POST", **data, preview_id=card["preview_id"], confirm=True)
    with desktop(tmp_path) as t:
        assert call(t, path)["items"][0]["title"] == LONG
        assert call(t, route(B) + "/copies")["items"] == []
        call(t, route(B) + "/copies/" + data["article_id"], "DELETE", 409, **consent(call(t, route(B))))
        off = call(
            t, route(A) + "/setting", "PUT", **consent(result), setting="public_news", enabled=False
        )
        call(t, path, status=409)
        call(t, route(A) + "/setting", "PUT", **consent(off), setting="public_news", enabled=True)
        assert call(t, path)["items"] == []
        assert call(t, route(B))["version"] == 1


def test_revised_or_conflicting_article_cannot_be_granted_from_an_earlier_preview(desk):
    path = route(A) + "/copies"
    data = original(desk)
    card = call(desk, path + "/preview", "POST", **data)
    receive(desk, BODY.replace(FINISH, "冲突版本的尾部。"), ref="second-copy")
    assert not candidates(desk, A, "public_news", query=LONG)["items"]
    call(desk, path + "/preview", "POST", 409, **data)
    call(desk, path, "POST", 409, **data, preview_id=card["preview_id"], confirm=True)
    assert call(desk, path)["items"] == []


def test_selector_bound_to_active_scope_and_local_metadata(desk):
    t = desk
    for kind in ["research", "projects"]:
        candidates(t, A, kind, 409)
    initial = enable(t, A)
    project(t, "虚构候选方案", follow=False)
    rows = candidates(t, A, "projects")["items"]
    assert {item["title"] for item in rows} == {t.first["name"], t.second["name"]}
    assert all(set(r) == {"title", "id", "version", "updated_at", "intro_version"} for r in rows)
    assert "2031" not in str([r["title"] for r in rows])
    research = candidates(t, A, "research")
    assert PRIVATE not in str(research)
    assert t.entry["id"] in {r["id"] for r in research["items"]}
    assert candidates(t, A, "research", query="%_")["items"] == []
    candidates(t, A, "research", 422, offset=-1)
    candidates(t, A, "research", 422, body="不得带入正文")
    candidates(t, A, "daily", 422)
    call(t, route(A) + "/candidates", "POST", 409, version=1, kind="research")
    assert call(t, route(A)) == initial


def test_pages_exclude_other_owners_and_keep_independent_revision_pair(desk):
    t = desk
    enable(t, A)
    with writing(t.state.db) as db:
        for pos in range(15):
            db.add(Project(name=f"虚构批次{pos}", owner_id=OWNER))
            db.add(Project(name=f"虚构批次{pos}", owner_id=OWNER, state="active"))
            db.add(Project(name="虚构批次不可见", owner_id="other", state="active"))
    first = candidates(t, A, "projects", query="虚构批次")
    second = candidates(t, A, "projects", query="虚构批次", offset=12)
    assert len(first["items"]) == 12 and first["more"]
    assert len(second["items"]) == 3 and not second["more"]
    assert len({item["id"] for item in first["items"] + second["items"]}) == 15
    [choice] = candidates(t, A, "projects", query="内部原型")["items"]
    request = dict(
        version=first["version"],
        source_id=choice["id"],
        source_version=choice["version"],
        intro_version=choice["intro_version"],
    )
    url = route(A) + "/progress"
    versions = call(t, url + "/versions", "POST", **request)
    assert set(versions) == {*request, "schema_version", "scope_versions"}
    assert set(versions["scope_versions"]) == {"progress", "due"}
    assert "2031-06-19" not in str(versions)
    data = dict(**request, scope_versions=versions["scope_versions"], progress=CARD)
    view = call(t, url + "/preview", "POST", **data)
    assert view["progress"] == CARD
    call(t, url + "/versions", "POST", 409, **(request | {"intro_version": 999}))
    altered = data | {"progress": CARD | {"due": ""}}
    call(t, url, "POST", 409, **altered, preview_id=view["preview_id"], confirm=True)
    saved = call(t, url, "POST", **data, preview_id=view["preview_id"], confirm=True)
    assert saved["items"][0]["progress"] == CARD
    call(t, url + "/versions", "POST", 409, **request)


def test_per_device_raw_copy_explicit_preview_approval_and_withdrawal(desk):
    t = desk
    path = route(A) + "/copies"
    result = candidates(t, A, "public_news")
    titles = [r["title"] for r in result["items"]]
    assert LONG in titles and FIRST not in titles and GAP not in titles
    assert FINISH not in str(result)
    data = original(t)
    card = call(t, path + "/preview", "POST", **data)
    assert card["text"] == LONG_TEXT and card["title"] == LONG
    assert not card["approved"] and not card["replaces"]
    assert call(t, path)["items"] == []
    assert all(s not in str(card) for s in ("report_id", "approval", "origin_id", "虚构晚间资讯"))
    decision = dict(**data, confirm=True, preview_id=card["preview_id"])
    call(t, path, "POST", 422, **data, confirm=True)
    call(t, path, "POST", 422, **(decision | {"confirm": 1}))
    call(t, path, "POST", 422, **decision, text="不能提交自写原文")
    call(t, route(B) + "/copies", "POST", 409, **decision)
    saved = call(t, path, "POST", **decision)
    assert saved["approved"] and saved["version"] == data["version"] + 1
    call(t, path, "POST", 409, **decision)
    assert call(t, route(B) + "/copies")["items"] == []
    records = call(t, path)
    assert records["version"] == saved["version"] and FINISH not in str(records)
    [current] = records["items"]
    assert current == dict(
        title=LONG, article_version=data["article_version"], article_id=data["article_id"]
    )
    latest = data | {"version": saved["version"]}
    current_card = call(t, path + "/preview", "POST", **latest)
    assert current_card["approved"] and not current_card["replaces"]
    assert current_card["text"] == LONG_TEXT
    call(t, path, "POST", 409, **latest, preview_id=current_card["preview_id"], confirm=True)
    url = path + "/" + current["article_id"]
    call(t, url, "DELETE", 422, version=saved["version"])
    call(t, url, "DELETE", 409, **consent(data))
    removed = call(t, url, "DELETE", **consent(saved))
    assert not removed["approved"] and removed["version"] == saved["version"] + 1
    assert call(t, path)["items"] == []


def test_changed_receipt_hides_title_and_text_but_allows_cleanup(desk):
    t = desk
    path = route(A) + "/copies"
    data = original(t)
    card = call(t, path + "/preview", "POST", **data)
    saved = call(t, path, "POST", **data, confirm=True, preview_id=card["preview_id"])
    with writing(t.state.db) as db:
        db.scalars(select(Entry).filter_by(owner_id=OWNER, body=BODY)).one().touch()
    assert call(t, path)["items"] == [
        dict(article_id=data["article_id"], title=None, article_version=None)
    ]
    latest = data | {"version": saved["version"]}
    refreshed = call(t, path + "/preview", "POST", **latest)
    assert not refreshed["approved"] and refreshed["replaces"]
    call(t, path, "POST", 409, **latest, confirm=True, preview_id=card["preview_id"])
    call(t, path + "/" + data["article_id"], "DELETE", **consent(saved))
    assert call(t, path)["items"] == []


@pytest.mark.parametrize("reason", ["legacy", "disabled", "expired", "revoked", "other"])
def test_closed_access_blocks_original_preview_and_confirmation(desk, reason):
    t = desk
    path = route(A)
    data = original(t)
    card = call(t, path + "/copies/preview", "POST", **data)
    with writing(t.state.db) as db:
        phone = db.get(Phone, A)
        scope = db.get(PhoneScope, A)
        if reason == "legacy":
            scope.legacy = True
        elif reason == "disabled":
            scope.public_news = False
        elif reason == "expired":
            phone.expires_at = NOW
        elif reason == "revoked":
            phone.revoked_at = NOW
        else:
            phone.owner_id = scope.owner_id = "other"
    code = 404 if reason == "other" else 409
    call(t, path + "/candidates", "POST", code, version=data["version"], kind="public_news")
    call(t, path + "/copies", status=code)
    call(t, path + "/copies/preview", "POST", code, **data)
    call(t, path + "/copies", "POST", code, **data, confirm=True, preview_id=card["preview_id"])


def test_upgrade_and_enable_are_distinct_and_desk_requires_exact_summary_review(desk):
    t = desk
    with writing(t.state.db) as db:
        row = db.get(PhoneScope, A)
        row.legacy = True
        row.projects = True
    url = route(A)
    initial = call(t, url)
    setting = url + "/setting"
    for key in ("research", "projects", "public_news", "upgrade"):
        call(t, setting, "PUT", 409, **consent(initial), setting=key, enabled=True)
    call(t, setting, "PUT", 422, version=initial["version"], setting="upgrade", enabled=False)
    assert call(t, url) == initial
    closed = call(t, setting, "PUT", **consent(initial), setting="upgrade", enabled=False)
    assert not any(closed[k] for k in ("legacy", "public_news", "research", "projects"))
    call(t, setting, "PUT", 409, **consent(closed), setting="upgrade", enabled=False)
    call(t, setting, "PUT", 422, **consent(closed), setting="research", enabled=True, projects=True)
    live = call(t, setting, "PUT", **consent(closed), setting="research", enabled=True)
    assert live["research"] and not live["projects"] and not live["public_news"]
    data = dict(
        version=live["version"],
        kind="research",
        source_id=t.entry["id"],
        source_version=t.entry["version"],
        intro_version=0,
        summary="已做好访谈准备。",
    )
    review = call(t, url + "/summaries/preview", "POST", **data)
    confirm = url + "/summaries/confirm"
    call(t, confirm, "POST", 422, **data, confirm=True)
    approved = dict(**data, confirm=True, preview_id=review["preview_id"])
    call(t, confirm, "POST", 409, **(approved | {"summary": "尚未核准的变更。"}))
    saved = call(t, confirm, "POST", **approved)
    assert saved["summaries"][0]["summary"] == data["summary"]
    removed = call(t, setting, "PUT", **consent(saved), setting="research", enabled=False)
    opened = call(t, setting, "PUT", **consent(removed), setting="research", enabled=True)
    assert opened["summaries"] == []
    assert call(t, route(B))["public_news"] and not call(t, route(B))["research"]
