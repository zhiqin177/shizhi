"""Delayed replies in a fictional store. No device keys, sockets or model calls."""

from types import SimpleNamespace

import pytest
import test_final_phone_delivery as delivery
from fastapi.testclient import TestClient
from library_support import call, consent
from sqlalchemy import select
from test_final_device_policy import (
    CARD,
    NOTE,
    NOW,
    PRIVATE,
    A,
    B,
    approve,
    draft,
    enable,
    progress,
    route,
)
from test_final_phone_delivery import BODY, FINISH, FIRST, LONG, confirm_copy, prepare_copy

from app.core.config import OWNER
from app.core.errors import AppError
from app.models import library
from app.models.briefs import Phone
from app.models.library import Entry
from app.models.phone_scope import PhoneScope
from app.reader import reader_app
from app.repositories.owned import writing
from app.schemas.briefs import Command
from app.schemas.library import Decision
from app.services import briefs, phone_copies, phones

device_lab = delivery.device_lab
CHANGED = (409, "projection_changed")
DENIED = (401, "reader_denied")


def interrupted(t, operation, interrupt, expected, **fields):
    t.on_response = interrupt
    with pytest.raises(AppError) as exc:
        t.send(operation, **fields)
    assert t.on_response is None
    assert (exc.value.status, exc.value.code) == expected
    assert not any(s in exc.value.message for s in (LONG, FINISH, NOTE, PRIVATE, A, B, CARD["alias"]))


def withdraw_copy(t):
    choice = prepare_copy(t)
    version = confirm_copy(t, choice)

    def withdraw():
        with writing(t.state.db) as db:
            phone_copies.withdraw(
                db, OWNER, A, choice.article_id, Decision(version=version, confirm=True)
            )

    return withdraw


def edit_receipt(t):
    with writing(t.state.db) as db:
        receipt = db.scalars(select(Entry).filter_by(owner_id=OWNER, body=BODY)).one()
        receipt.edits = {"body": PRIVATE}
        receipt.touch()


@pytest.fixture
def history_cursor(device_lab):
    # desktop() has already installed the device clock. Unwind the history
    # clock before desktop() restores system time, even on assertion failure.
    initial, before = library.time, delivery.NOW
    with pytest.MonkeyPatch.context() as patch:

        def publish():
            cutoff = briefs.boundary(NOW, following=True)
            with writing(device_lab.state.db) as db:
                briefs.write_issue(db, OWNER, cutoff, cutoff)
            patch.setattr(delivery, "NOW", cutoff + 1)
            clock = SimpleNamespace(time_ns=lambda: (cutoff + 1) * 1_000_000)
            patch.setattr(library, "time", clock)
            return {"cutoff": cutoff}

        yield publish
    assert library.time is initial and delivery.NOW == before


def change_summary(t, action):
    enable(t, A)
    saved = approve(t, A, draft(t, A, t.entry, NOTE))
    assert NOTE in str(t.send("news"))

    def change():
        if action == "withdraw":
            slot = saved["summaries"][0]["id"]
            call(t, route(A) + "/summaries/" + slot, "DELETE", **consent(saved))
        else:
            call(t, "library/" + t.entry["id"], "PATCH", **consent(t.entry), body="已校正的虚构样本。")

    return change


@pytest.mark.parametrize("action", ["withdraw", "revise"])
def test_news_must_discard_changed_summary_without_ending_pairing(device_lab, action):
    t = device_lab
    change = change_summary(t, action)
    interrupted(t, "news", change, CHANGED)
    assert "phone.news.v1" in t.send("status")["capabilities"]
    for operation in ("news", "read", "feed"):
        fresh = str(t.send(operation))
        assert FIRST in fresh and NOTE not in fresh and PRIVATE not in fresh
    assert NOTE not in str(t.send("news", key=B))


@pytest.mark.parametrize("operation", ["news", "read", "feed"])
@pytest.mark.parametrize("history", [False, True])
def test_withdrawn_public_excerpt_never_leaves_inflight_page(
    device_lab, monkeypatch, operation, history, history_cursor
):
    t = device_lab
    fields = history_cursor() if history else {}
    assert FIRST in str(t.send(operation, **fields))
    http_interrupted(t, monkeypatch, operation, lambda: edit_receipt(t), CHANGED, **fields)
    assert t.send("status")["paired"]
    for device in (A, B):
        fresh = str(t.send(operation, key=device, **fields))
        assert FIRST not in fresh and PRIVATE not in fresh


@pytest.mark.parametrize("action", ["withdraw", "revise"])
@pytest.mark.parametrize("operation", ["read", "feed"])
def test_old_readers_keep_their_summary_denial_contract(device_lab, operation, action):
    t = device_lab
    change = change_summary(t, action)
    interrupted(t, operation, change, DENIED)
    assert t.send("status", features=False) == {"paired": True}
    assert NOTE not in str(t.send(operation))


def test_old_news_window_rejects_a_late_copy_withdrawal(device_lab, history_cursor):
    t = device_lab
    withdraw = withdraw_copy(t)
    fields = history_cursor()
    assert FINISH in str(t.send("news", **fields))
    interrupted(t, "news", withdraw, CHANGED, **fields)
    assert t.send("status")["paired"]
    for device in (A, B):
        assert FINISH not in str(t.send("news", key=device, **fields))


def http_interrupted(
    t, monkeypatch, operation, interrupt, expected, *, hints=("1",), foreign_origin=False, **fields
):
    """A test-only opaque envelope around the production request and response policies."""
    origin = "http://localhost:49385"
    endpoint = SimpleNamespace(vault=t.placeholder_vault, mode="preview", origin=origin)
    packet = {"id": A, "iv": "x" * 16, "encrypted": "x" * 28}
    attempted = []

    def seal(key, _opaque, data, _iv):
        assert key == A
        attempted.append(data)
        assert interrupt is not None
        interrupt()
        return packet

    def parse(_opaque, request):
        assert request.id == A
        return Command(operation=operation, **fields)

    headers = [
        ("origin", "http://localhost:48901" if foreign_origin else origin),
        ("x-shizhi-action", "1"),
    ]
    headers.extend(("x-shizhi-reader-refresh", value) for value in hints)
    with monkeypatch.context() as patch:
        patch.setattr(phones, "command", parse)
        patch.setattr(phones, "encrypted_response", seal)
        app = reader_app(t.state.db, endpoint, lambda: delivery.NOW)
        with TestClient(app, base_url=origin, client=("127.0.0.1", 40010)) as wire:
            response = wire.post("/api/v1/reading", json=packet, headers=headers)
    assert len(attempted) == int(interrupt is not None)
    assert response.status_code == expected[0]
    assert response.headers["cache-control"] == "no-store"
    assert set(response.json()) == {"error"}
    assert set(response.json()["error"]) == {"code", "message"}
    assert response.json()["error"]["code"] == expected[1]
    assert not any(
        s in response.text for s in (LONG, FINISH, PRIVATE, NOTE, A, B, CARD["alias"], "encrypted")
    )
    return attempted[0].decode() if attempted else None


@pytest.mark.parametrize("operation", ["read", "feed", "projects"])
@pytest.mark.parametrize("action", ["withdraw", "revise"])
def test_refresh_hint_preserves_active_device_but_never_sends_invalid_content(
    device_lab, monkeypatch, operation, action
):
    t = device_lab
    if operation == "projects":
        enable(t, A)
        saved = approve(t, A, progress(t, A))
        marker = CARD["alias"]

        def change():
            if action == "withdraw":
                slot = saved["items"][0]["id"]
                call(t, route(A) + "/summaries/" + slot, "DELETE", **consent(saved))
            else:
                call(t, "projects/" + t.second["id"], "PATCH", **consent(t.second), state="paused")

    else:
        change = change_summary(t, action)
        marker = NOTE
    assert marker in http_interrupted(t, monkeypatch, operation, change, CHANGED)
    assert t.send("status")["paired"]
    for device in (A, B):
        assert marker not in str(t.send(operation, key=device))


@pytest.mark.parametrize("hints", [(), ("0",), ("true",), ("1,1",), ("1", "1")])
def test_only_a_single_opt_in_can_change_older_denial_semantics(device_lab, monkeypatch, hints):
    t = device_lab
    change = change_summary(t, "withdraw")
    assert NOTE in http_interrupted(t, monkeypatch, "read", change, DENIED, hints=hints)


@pytest.mark.parametrize("operation", ["read", "feed", "projects"])
def test_single_original_change_is_not_a_device_denial(device_lab, monkeypatch, operation):
    t = device_lab
    withdraw = withdraw_copy(t)
    assert FINISH in str(t.send("news"))
    assert FINISH not in http_interrupted(t, monkeypatch, operation, withdraw, CHANGED)
    assert "phone.news.v1" in t.send("status")["capabilities"]
    assert FINISH not in str(t.send("news"))


@pytest.mark.parametrize("action", ["copy", "withdraw", "revise"])
def test_advertised_status_is_identical_after_only_content_changes(device_lab, action):
    t = device_lab
    change = withdraw_copy(t) if action == "copy" else change_summary(t, action)
    status = t.send("status")
    t.on_response = change
    assert t.send("status") == status
    assert t.on_response is None
    assert t.send("status", features=False) == {"paired": True}
    fresh = str(t.send("news"))
    assert LONG in fresh and FINISH not in fresh and NOTE not in fresh


@pytest.mark.parametrize("operation", ["status", "news", "feed"])
@pytest.mark.parametrize("action", ["revoke", "expire", "scope", "legacy", "version", "reopen"])
def test_authorization_changes_cannot_be_downgraded_to_refresh(
    device_lab, monkeypatch, operation, action
):
    t = device_lab
    enable(t, A)
    approve(t, A, draft(t, A, t.entry, NOTE))

    def change():
        if action == "revoke":
            phones.revoke(t.state.db, OWNER, A)
        elif action in ("scope", "reopen"):
            enable(t, A, research=False)
            if action == "reopen":
                enable(t, A)
        else:
            with writing(t.state.db) as db:
                if action == "expire":
                    db.get(Phone, A).expires_at = NOW
                elif action == "legacy":
                    db.get(PhoneScope, A).legacy = True
                else:
                    db.get(PhoneScope, A).touch()

    if operation == "feed":
        http_interrupted(t, monkeypatch, operation, change, DENIED)
    else:
        interrupted(t, operation, change, DENIED)
    assert NOTE not in str(t.send("news", key=B))


@pytest.mark.parametrize(
    "operation,fields",
    [
        ("news", {}),
        ("read", {"cutoff": NOW}),
        ("feed", {"before": NOW}),
        ("projects", {"news_offset": 0}),
    ],
)
def test_refresh_hint_never_authorizes_a_hidden_projection_or_fields(
    device_lab, monkeypatch, operation, fields
):
    t = device_lab
    enable(t, A, news=False)
    http_interrupted(t, monkeypatch, operation, None, DENIED, **fields)
    http_interrupted(
        t, monkeypatch, operation, None, (403, "wrong_origin"), foreign_origin=True, **fields
    )


def test_refresh_hint_never_upgrades_legacy_readers(device_lab, monkeypatch):
    t = device_lab
    with writing(t.state.db) as db:
        db.get(PhoneScope, A).legacy = True
    for op in ("news", "feed"):
        http_interrupted(t, monkeypatch, op, None, DENIED)
    assert t.send("status") == {"paired": True}
    assert FIRST in http_interrupted(t, monkeypatch, "read", lambda: edit_receipt(t), DENIED)
    assert FIRST not in str(t.send("read"))


@pytest.mark.parametrize("operation", ["news", "read", "feed"])
@pytest.mark.parametrize(
    "action", ["expiry", "revoke", "other_device", "narrow", "source", "unrelated"]
)
def test_change_during_the_last_source_check_never_releases_old_bytes(
    device_lab, monkeypatch, operation, action
):
    t = device_lab
    original = phones._authorized_payload
    checked = []

    def while_checking(*args, **kwargs):
        result = original(*args, **kwargs)
        checked.append(True)
        if len(checked) == 2:
            if action == "expiry":
                monkeypatch.setattr(phones, "now_ms", lambda: NOW + 86_400_000)
            elif action == "revoke":
                phones.revoke(t.state.db, OWNER, A)
            elif action == "other_device":
                with writing(t.state.db) as db:
                    db.get(Phone, A).created_at += 1
            elif action == "narrow":
                enable(t, A, news=False)
            elif action == "source":
                edit_receipt(t)
            else:
                enable(t, B)
        return result

    monkeypatch.setattr(phones, "_authorized_payload", while_checking)
    if action == "unrelated":
        assert FIRST in str(t.send(operation))
    else:
        expected = CHANGED if action == "source" else DENIED
        http_interrupted(t, monkeypatch, operation, lambda: None, expected)
    assert 2 <= len(checked) <= 3


def test_continuous_writes_never_trigger_unbounded_rechecks_or_clear_pairing(device_lab, monkeypatch):
    t = device_lab
    original = phones._authorized_payload
    checks = []

    def always_busy(*args, **kwargs):
        reply = original(*args, **kwargs)
        checks.append(True)
        assert len(checks) <= 3
        if len(checks) > 1:
            # Equal settings are a no-op. Force a different write on each pass
            # and verify the store really changed before testing the retry cap.
            before = call(t, route(B))
            after = enable(t, B, research=not before["research"])
            assert after["version"] == before["version"] + 1
        return reply

    with monkeypatch.context() as patch:
        patch.setattr(phones, "_authorized_payload", always_busy)
        with pytest.raises(AppError) as exc:
            t.send("news")
        assert exc.value.status == 503
        assert FIRST not in exc.value.message
    assert len(checks) == 3
    assert t.send("status")["paired"]
    assert FIRST in str(t.send("news"))


@pytest.mark.parametrize("action", ["revoke", "scope", "expiry", "withdraw"])
def test_known_final_change_takes_precedence_over_a_busy_store(device_lab, monkeypatch, action):
    t = device_lab
    checks = []
    original = phones._authorized_payload
    withdraw = withdraw_copy(t)

    def racing_write(*args, **kwargs):
        reply = original(*args, **kwargs)
        checks.append(True)
        if len(checks) == 2:
            enable(t, B)
        elif len(checks) == 3:
            if action == "revoke":
                phones.revoke(t.state.db, OWNER, A)
            elif action == "scope":
                enable(t, A, news=False)
            elif action == "withdraw":
                withdraw()
            else:
                with writing(t.state.db) as db:
                    db.get(Phone, A).expires_at = NOW
        return reply

    with monkeypatch.context() as patch:
        patch.setattr(phones, "_authorized_payload", racing_write)
        expected = CHANGED if action == "withdraw" else DENIED
        http_interrupted(t, monkeypatch, "news", lambda: None, expected)
    assert len(checks) == 3
    assert FIRST in str(t.send("news", key=B))


@pytest.mark.parametrize("operation", ["read", "feed"])
def test_unnegotiated_reader_cannot_receive_a_withdrawn_public_excerpt(device_lab, operation):
    t = device_lab
    assert FIRST in str(t.send(operation))
    interrupted(t, operation, lambda: edit_receipt(t), DENIED)
    assert FIRST not in str(t.send(operation))


@pytest.mark.parametrize("operation", ["read", "feed"])
def test_summary_only_readers_can_refresh_without_gaining_news(device_lab, monkeypatch, operation):
    t = device_lab
    enable(t, A, news=False)
    saved = approve(t, A, draft(t, A, t.entry, NOTE))
    slot = saved["summaries"][0]["id"]

    def withdraw():
        call(t, route(A) + "/summaries/" + slot, "DELETE", **consent(saved))

    attempted = http_interrupted(t, monkeypatch, operation, withdraw, CHANGED)
    assert NOTE in attempted and FIRST not in attempted
    assert "phone.news.v1" not in t.send("status")["capabilities"]
    assert not t.send(operation)["items"]
    http_interrupted(t, monkeypatch, "news", None, DENIED)
