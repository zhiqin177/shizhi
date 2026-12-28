"""Duplicate original approvals must never revoke an otherwise live simulated phone."""

from concurrent.futures import ThreadPoolExecutor

import pytest
import test_final_phone_delivery as delivery
from sqlalchemy import event, select
from test_final_device_policy import NOW, A, B, enable
from test_final_phone_delivery import BODY, FINISH, FIRST, LONG, confirm_copy, prepare_copy

from app.core.config import OWNER
from app.core.errors import AppError
from app.models.briefs import Phone
from app.models.insights import Article
from app.models.library import Entry
from app.models.phone_scope import PhoneScope
from app.repositories.owned import writing
from app.schemas.library import Decision
from app.services import phone_copies, phone_scope, phones

device_lab = delivery.device_lab


def state(t):
    with phones.snapshot(t.state.db) as db:
        row = db.get(PhoneScope, A)
        return row.version, phone_scope.original_grants(db, row)


def reject(t, choice, key=A):
    with pytest.raises(AppError) as exc:
        confirm_copy(t, choice, key)
    assert (exc.value.status, exc.value.code) == (409, "stale_preview")
    assert not any(s in exc.value.message for s in (FINISH, LONG, A, B))
    return exc.value.message


@pytest.mark.parametrize("operation", ["news", "status", "feed", "read", "projects"])
def test_fresh_preview_of_same_grant_cannot_end_an_inflight_read(device_lab, operation):
    t = device_lab
    first = prepare_copy(t)
    assert confirm_copy(t, first) == first.version + 1
    fresh = prepare_copy(t)
    assert fresh.preview_id != first.preview_id
    before = state(t)
    expected = t.send(operation)
    failures = []

    def repeat():
        try:
            confirm_copy(t, fresh)
        except AppError as exc:
            failures.append((exc.status, exc.code))

    t.on_response = repeat
    assert t.send(operation) == expected
    assert failures == [(409, "stale_preview")]
    assert state(t) == before
    assert t.send("status", features=False) == {"paired": True}
    assert FINISH in str(t.send("news"))
    assert FINISH not in str(t.send("news", key=B))


def test_repeat_rejected_without_writes(device_lab):
    t = device_lab
    first = prepare_copy(t)
    confirm_copy(t, first)
    fresh = prepare_copy(t)
    before = state(t)
    engine = t.state.db.kw["bind"]
    writes = []

    def record(_conn, _cursor, statement, *_):
        verb = statement.split()[0].upper()
        if verb in {"INSERT", "UPDATE", "DELETE", "REPLACE"}:
            writes.append(verb)

    event.listen(engine, "before_cursor_execute", record)
    try:
        error = reject(t, fresh)
        assert "已核准" in error and "重复" in error
        assert reject(t, fresh) == error
        assert reject(t, first) != error
        assert reject(t, fresh.model_copy(update={"preview_id": first.preview_id})) != error
        assert reject(t, fresh, key=B) != error
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert not writes
    assert state(t) == before
    assert FINISH not in str(t.send("news", key=B))


def test_revised_receipt_needs_new_preview_even_when_its_visible_text_matches(device_lab):
    t = device_lab
    confirm_copy(t, prepare_copy(t))
    stale = prepare_copy(t)
    before = state(t)
    with writing(t.state.db) as db:
        db.scalars(select(Entry).filter_by(owner_id=OWNER, body=BODY)).one().touch()
    assert FINISH not in str(t.send("news"))
    reject(t, stale)
    assert state(t) == before
    replacement = prepare_copy(t)
    assert replacement.version == stale.version and replacement.preview_id != stale.preview_id
    t.on_response = lambda: confirm_copy(t, replacement)
    with pytest.raises(AppError) as exc:
        t.send("news")
    assert (exc.value.status, exc.value.code) == (409, "projection_changed")
    version, grants = state(t)
    assert version == before[0] + 1 and grants != before[1]
    reject(t, replacement)
    assert FINISH in str(t.send("news"))
    assert FINISH not in str(t.send("news", key=B))


@pytest.mark.parametrize("action", ["withdraw_reapprove", "disable_reopen"])
def test_two_real_policy_changes_still_reject_the_pending_reply(device_lab, action):
    t = device_lab
    first = prepare_copy(t)
    version = confirm_copy(t, first)
    stale = prepare_copy(t)
    before = state(t)

    def change():
        if action == "withdraw_reapprove":
            with writing(t.state.db) as db:
                phone_copies.withdraw(
                    db, OWNER, A, first.article_id, Decision(version=version, confirm=True)
                )
            reject(t, stale)
            assert FINISH not in str(t.send("news"))
            confirm_copy(t, prepare_copy(t))
        else:
            for enabled in (False, True):
                enable(t, A, news=enabled, research=False, projects=False)
            reject(t, stale)

    t.on_response = change
    with pytest.raises(AppError) as exc:
        t.send("news")
    assert (exc.value.status, exc.value.code) == (401, "reader_denied")
    after = state(t)
    assert after[0] == before[0] + 2
    assert (after[1] == before[1]) == (action == "withdraw_reapprove")
    assert (FINISH in str(t.send("news"))) == (action == "withdraw_reapprove")
    assert FINISH not in str(t.send("news", key=B))


@pytest.mark.parametrize("action", ["expire", "revoke"])
def test_real_device_denial_precedes_duplicate_detection(device_lab, action):
    t = device_lab
    confirm_copy(t, prepare_copy(t))
    fresh = prepare_copy(t)
    if action == "expire":
        with writing(t.state.db) as db:
            db.get(Phone, A).expires_at = NOW
    else:
        phones.revoke(t.state.db, OWNER, A)
    assert "已核准" not in reject(t, fresh)
    with pytest.raises(AppError) as exc:
        t.send("status")
    assert (exc.value.status, exc.value.code) == (401, "reader_denied")


def test_only_one_competing_confirmation_can_succeed(device_lab):
    t = device_lab
    choice = prepare_copy(t)

    def submit():
        try:
            return confirm_copy(t, choice)
        except AppError as exc:
            assert (exc.status, exc.code) == (409, "stale_preview")
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(submit) for _ in range(2)]
        results = [future.result(timeout=10) for future in futures]
    assert results.count(choice.version + 1) == results.count(None) == 1
    assert state(t)[0] == choice.version + 1
    assert FINISH in str(t.send("news"))


def test_another_pending_preview_is_still_valid_until_its_first_confirmation(device_lab):
    t = device_lab
    first = prepare_copy(t)
    version = confirm_copy(t, first)
    with phones.snapshot(t.state.db) as db:
        other = db.scalars(select(Article).filter_by(owner_id=OWNER, title=FIRST)).one()
        request = phone_copies.PreviewRequest(
            article_id=other.id, article_version=other.version, version=version
        )
        preview = phone_copies.preview(db, OWNER, A, request)
        pending = phone_copies.ConfirmRequest(
            **request.model_dump(), preview_id=preview.preview_id, confirm=True
        )
    try:
        confirm_copy(t, prepare_copy(t))
    except AppError as exc:
        assert exc.code == "stale_preview"
    assert confirm_copy(t, pending) == version + 1
    reject(t, pending)
    assert set(state(t)[1]) == {first.article_id, pending.article_id}
    assert FINISH not in str(t.send("news", key=B))


@pytest.mark.parametrize("operation", ["news", "status", "feed", "read", "projects"])
@pytest.mark.parametrize("personal", [True, False])
def test_saving_unchanged_scope_cannot_revoke_pending_read(device_lab, operation, personal):
    t = device_lab
    if personal:
        enable(t, A)
    confirm_copy(t, prepare_copy(t))
    before = state(t)
    previous = t.send(operation)
    t.on_response = lambda: enable(t, A, research=personal, projects=personal)
    assert t.send(operation) == previous
    assert t.on_response is None
    assert state(t) == before
    assert FINISH in str(t.send("news"))
    assert FINISH not in str(t.send("news", key=B))


def test_identical_switches_are_not_a_noop_for_legacy_scope(device_lab):
    t = device_lab
    with writing(t.state.db) as db:
        row = db.get(PhoneScope, A)
        row.legacy = True
        before = row.version
    assert t.send("status") == {"paired": True}
    updated = enable(t, A, research=False, projects=False)
    assert not updated["legacy"] and updated["version"] == before + 1
    assert FINISH not in str(t.send("news"))
    assert t.send("projects")["items"] == []
