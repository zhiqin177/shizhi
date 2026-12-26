"""Authenticated local thought edits, independent source lifetime, and race checks."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier

import pytest
from library_support import call, consent
from sqlalchemy import delete, func, select, update
from test_reading import BODY, VERSION, pair, prepare, save
from test_research_replay import offline

from app.api.routes import logged_in
from app.core.config import OWNER
from app.models.library import Origin
from app.models.reading import ReadingPin
from app.models.reading_notes import ReadingNote
from app.repositories.owned import writing

NOTES = "reading/notes"
THOUGHT = "  待核对：第二组 🌱\n注意月份差异。  "


def add(t, pin, status=201, **edits):
    body = dict(pin_id=pin.split("/")[-1], pin_version=1, confirm=True)
    return call(t, NOTES, "POST", status, **(body | edits))


def url(note):
    return NOTES + "/" + note["id"]


def show(t, note, status=200, context=0):
    return call(t, url(note), version=note["version"], context=context, status=status)


def edit(t, note, thought, status=200):
    return call(t, url(note), "PUT", status, **consent(note), thought=thought)


def remove(t, note, status=200):
    return call(t, url(note), "DELETE", status, **consent(note))


def test_shared_pin_undo_edit_independent_history(paths):
    with offline(paths) as t:
        ref = prepare(t)
        pin, image = pair(t, ref, 1)
        a = add(t, pin)
        b = add(t, pin, thought=THOUGHT)
        assert a["id"] != b["id"]
        assert show(t, a)["thought"] == ""
        assert show(t, b)["thought"] == THOUGHT
        detail = show(t, b, context=3)
        assert detail["status"] == "available"
        assert detail["pin"] == call(t, pin, version=1, context=3)
        assert detail["pin"]["span"]["before"] == "二号\n"
        assert detail["pin"]["span"]["quote"] == "  原句。"
        assert "content" not in detail["pin"]["figures"][0]
        assert call(t, image, **VERSION)["caption"] == "乙图"
        assert remove(t, a) == {"removed": True}
        show(t, a, 404)
        assert call(t, NOTES) == [b]
        assert show(t, b, context=3) == detail
        assert call(t, "library/" + ref["id"])["body"] == BODY
    with offline(paths) as t:
        assert call(t, NOTES) == [b] and show(t, b, context=3) == detail
        assert edit(t, b, THOUGHT) == b
        changed = edit(t, b, "换一种想法")
        assert changed["version"] == b["version"] + 1
        show(t, b, 409)
        edit(t, b, "过时想法", 409)
        remove(t, b, 409)
        assert show(t, changed)["thought"] == "换一种想法"
        empty = edit(t, changed, "")
        assert show(t, empty)["thought"] == ""
        remove(t, empty)
        assert not call(t, NOTES)
        assert call(t, image, **VERSION)["caption"] == "乙图"


@pytest.mark.parametrize("remove_target", ["pin", "entry"])
def test_removed_position_or_entry_never_rebinds_and_thought_can_be_updated(paths, remove_target):
    with offline(paths) as t:
        ref = prepare(t)
        pin = save(t, ref)
        a = add(t, pin, thought=THOUGHT)
        b = add(t, pin, thought="独立的想法")
        if remove_target == "pin":
            call(t, pin, "DELETE", version=1, confirm=True)
            replacement = save(t, ref)
            assert replacement != pin
        else:
            call(t, "library/" + ref["id"], "DELETE", **consent(ref))
        add(t, pin, 404)
        with t.client.app.state.db() as db:
            assert list(db.scalars(select(ReadingNote.pin_id))) == [None, None]
        for row in (a, b):
            note = show(t, row)
            assert note["status"] == "removed" and note["message"]
            assert note["pin"] is None and BODY not in str(note)
    with offline(paths) as t:
        assert show(t, a)["thought"] == THOUGHT
        assert show(t, b)["thought"] == "独立的想法"
        revised = edit(t, b, "更正了想法")
        assert show(t, revised)["pin"] is None and show(t, revised)["thought"] == "更正了想法"
        remove(t, a)
        assert call(t, NOTES) == [revised]


def test_favorite_chain_keeps_quote_edit_only_keeps_thought(user):
    ref = prepare(user)
    pin = save(user, ref)
    a = add(user, pin, thought=THOUGHT)
    for favorite in [True, False, True]:
        ref = call(user, "library/" + ref["id"], "PATCH", **consent(ref), favorite=favorite)
        assert show(user, a)["pin"]["current_version"] == ref["version"]
    ref = call(user, "library/" + ref["id"], "PATCH", **consent(ref), body="改版。\n" + BODY)
    call(user, "library/" + ref["id"], "PATCH", **consent(ref), favorite=False)
    result = show(user, a)
    assert result["thought"] == THOUGHT and result["status"] == "unavailable" and result["pin"] is None
    assert "原句" not in str(result)
    add(user, pin, 409)
    remove(user, a)


@pytest.mark.parametrize("alter", ["pin", "source", "ownership"])
def test_hidden_or_damaged_selection_no_reusable_excerpt(user, alter):
    pin = save(user, prepare(user))
    row = add(user, pin, thought="单独想法")
    with writing(user.state.db) as db:
        if alter == "pin":
            db.execute(update(ReadingPin).values(binding="{}"))
        elif alter == "source":
            db.execute(delete(Origin))
        else:
            db.execute(update(ReadingPin).values(owner_id="other"))
    result = show(user, row)
    assert result["pin"] is None and result["status"] == "unavailable"
    assert result["thought"] == "单独想法"


@pytest.mark.parametrize(
    "fields,status",
    [
        (dict(confirm=1), 422),
        (dict(confirm=False), 422),
        (dict(pin_version=True), 422),
        (dict(pin_version=2), 409),
        (dict(pin_id="0" * 32), 404),
        (dict(thought="a" * 1025), 422),
        (dict(thought="\x01"), 422),
        (dict(thought="\x81"), 422),
        (dict(thought="\u202e"), 422),
        (dict(thought="密码：此为虚构文字"), 422),
        (dict(quote=BODY), 422),
        (dict(owner_id="other"), 422),
        (dict(send=True), 422),
    ],
)
def test_invalid_create_rejected_and_not_saved(user, fields, status):
    add(user, save(user, prepare(user)), status, **fields)
    assert not call(user, NOTES)


def test_no_laundering_current_credentials_or_switching_original(user):
    pin = save(user, prepare(user))
    synthetic = user.state.config.read().invite
    add(user, pin, 422, thought="临时 " + synthetic)
    a = add(user, pin, thought="甲" * 1024)
    edit(user, a, synthetic, 422)
    for data in [dict(thought="换", pin_id="f" * 32), dict(thought=None), dict(quote="无法自行指定")]:
        call(user, url(a), "PUT", 422, **consent(a), **data)
    call(user, url(a), "DELETE", 422, confirm=1, version=1)
    call(user, url(a), "PUT", 422, confirm=False, version=1, thought="不批准")
    assert show(user, a)["thought"] == "甲" * 1024
    call(user, url(a), status=422)
    show(user, a, 422, context=97)
    with writing(user.state.db) as db:
        db.execute(update(ReadingNote).values(thought=synthetic))
    show(user, a, 422)
    assert call(user, NOTES) == [a]
    remove(user, a)


def test_list_is_metadata_only_and_paginates_equal_timestamps(user):
    pin = save(user, prepare(user))
    rows = [add(user, pin, thought=f"笔记{i}") for i in range(7)]
    with writing(user.state.db) as db:
        db.execute(update(ReadingNote).values(created_at=7))
        assert db.scalar(select(func.count()).select_from(ReadingNote)) == 7
    ordered = [r for offset in [0, 3, 6] for r in call(user, NOTES, offset=offset, limit=3)]
    assert [r["id"] for r in ordered] == sorted((r["id"] for r in rows), reverse=True)
    assert all(set(r) == {"id", "version", "created_at", "updated_at"} for r in ordered)
    assert set(ReadingNote.__table__.columns.keys()) == {
        "id",
        "version",
        "owner_id",
        "created_at",
        "updated_at",
        "pin_id",
        "pin_version",
        "thought",
    }
    assert not call(user, NOTES, offset=7)
    call(user, NOTES, status=422, limit=101)
    call(user, NOTES, status=422, offset=-1)


def test_only_current_local_reader_may_read_or_change(user):
    pin = save(user, prepare(user))
    row = add(user, pin, thought=THOUGHT)
    overrides = user.client.app.dependency_overrides
    try:
        overrides[logged_in] = lambda: "other"
        assert call(user, NOTES) == []
        add(user, pin, 404)
        show(user, row, 404)
        edit(user, row, "other", 404)
        remove(user, row, 404)
        for path, kwargs in [(NOTES, {}), (url(row), dict(version=1))]:
            overrides[logged_in] = iter([OWNER, "other"]).__next__
            call(user, path, status=401, **kwargs)
    finally:
        overrides.pop(logged_in)
    assert show(user, row)["thought"] == THOUGHT
    assert not user.calls and not user.accounts.calls
    user.client.cookies.clear()
    call(user, NOTES, status=401)
    show(user, row, 401)
    edit(user, row, "未登录", 401)
    remove(user, row, 401)


@pytest.mark.parametrize("change", ["remove_note", "remove_pin", "edit", "invalidate", "list_removed"])
def test_removal_between_snapshots_never_exposes_previous_body(user, change):
    pin = save(user, prepare(user))
    row = add(user, pin, thought=THOUGHT)
    invocations = []

    def check():
        invocations.append(1)
        if len(invocations) == 2:
            with writing(user.state.db) as db:
                if change in ("remove_note", "list_removed"):
                    db.execute(delete(ReadingNote))
                elif change == "remove_pin":
                    db.execute(delete(ReadingPin))
                elif change == "edit":
                    note = db.get(ReadingNote, row["id"])
                    note.thought = "另一条想法"
                    note.touch()
                else:
                    db.execute(delete(Origin))
        return OWNER

    overrides = user.client.app.dependency_overrides
    overrides[logged_in] = check
    try:
        if change == "list_removed":
            call(user, NOTES, status=409)
        else:
            show(user, row, 404 if change == "remove_note" else 409)
    finally:
        overrides.pop(logged_in)
    assert len(invocations) == 2


def test_parallel_edits_accept_one_version_only(user):
    row = add(user, save(user, prepare(user)), thought=THOUGHT)
    barrier = Barrier(2)

    def update_note(value):
        barrier.wait(timeout=5)
        response = user.client.put("/api/v1/" + url(row), json={**consent(row), "thought": value})
        assert response.headers["cache-control"] == "no-store"
        return response.status_code, value

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(update_note, ["甲想法", "乙想法"]))
    assert sorted(x[0] for x in outcomes) == [200, 409]
    accepted = next(value for code, value in outcomes if code == 200)
    assert show(user, {**row, "version": 2})["thought"] == accepted


def test_credential_rotation_blocks_previously_saved_passage(user, monkeypatch):
    pin = save(user, prepare(user))
    note = add(user, pin, thought=THOUGHT)
    protected = replace(user.state.config.read(), api_key=BODY[2:13])
    monkeypatch.setattr(user.state.config, "read", lambda: protected)
    result = show(user, note)
    assert result["pin"] is None and result["status"] == "unavailable"
    assert result["thought"] == THOUGHT
    add(user, pin, 409)


def test_credential_rotation_between_reads_never_exposes_thought(user, monkeypatch):
    note = add(user, save(user, prepare(user)), thought=THOUGHT)
    protected = replace(user.state.config.read(), api_key=THOUGHT[2:10])
    invocations = []

    def check():
        invocations.append(1)
        if len(invocations) == 2:
            monkeypatch.setattr(user.state.config, "read", lambda: protected)
        return OWNER

    overrides = user.client.app.dependency_overrides
    overrides[logged_in] = check
    try:
        show(user, note, 422)
    finally:
        overrides.pop(logged_in)
    assert len(invocations) == 2


def test_damaged_thought_can_still_be_discarded(user):
    note = add(user, save(user, prepare(user)))
    with writing(user.state.db) as db:
        db.execute(update(ReadingNote).values(thought="甲" * 1025))
    show(user, note, 422)
    remove(user, note)
    assert not call(user, NOTES)
