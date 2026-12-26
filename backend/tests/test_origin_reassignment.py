"""A known copy acquiring the text of another entry never acquires its owner's edits."""

import pytest
from library_support import call, consent, grant, upload
from sqlalchemy import event, select
from test_brief_issues import NOON, publish
from test_brief_issues import timeline as timeline
from test_research_replay import offline

from app.core.config import OWNER
from app.models.library import Edition, Entry, Origin, Source
from app.repositories.owned import writing
from app.services import library

BLUE = "青石测试记录，设备数量为二台。"
RED = "赤木测试记录，设备数量为五台。"
MINE = "本人改为六台，请继续核实。"
LATER = "再次检测设备数量为八台。"


@pytest.fixture
def frozen(timeline, monkeypatch):
    t = timeline
    monkeypatch.setattr(library, "now_ms", lambda: t.now)

    def record(_mapper, _connection, row):
        row.created_at = t.now

    for model in (Entry, Edition, Origin):
        event.listen(model, "before_insert", record)
    try:
        yield t
    finally:
        for model in (Entry, Edition, Origin):
            event.remove(model, "before_insert", record)
        assert not t.state.accounts.calls


def first_two(t):
    first = upload(t, "青石.md", BLUE)["entry"]
    assert upload(t, "早副本.md", BLUE)["action"] == "duplicates"
    second = upload(t, "赤木.md", RED)["entry"]
    call(t, "library/" + second["id"], "PATCH", **consent(second), favorite=True, body=MINE)
    return first["id"], second["id"]


def move(t):
    result = upload(t, "早副本.md", RED)
    assert result["action"] == "duplicates"
    return result["entry"]


@pytest.mark.parametrize("delta", [0, 1])
@pytest.mark.parametrize("changed", ["早副本.md", "赤木.md"])
def test_moved_copy_keeps_destination_lineage(frozen, delta, changed):
    t = frozen
    a, b = first_two(t)
    t.now += delta
    joined = move(t)
    assert joined["id"] == b
    assert move(t) == joined
    t.now += 10
    result = upload(t, changed, LATER)
    saved = call(t, "library/" + b)
    assert saved["body"] == MINE and saved["favorite"]
    assert call(t, "library/" + a)["body"] == BLUE
    if changed == "早副本.md":
        assert result["action"] == "added"
        assert result["entry"]["id"] not in (a, b)
        assert not result["entry"]["favorite"] and result["entry"]["body"] == LATER
        assert len(saved["versions"]) == 2
    else:
        assert result["action"] == "updated"
        assert result["entry"]["id"] == b
        assert len(saved["versions"]) == 3
    assert upload(t, changed, LATER)["action"] == "duplicates"


@pytest.mark.parametrize("before", [True, False])
def test_moved_copy_does_not_cross_issue_by_rounding_time(frozen, tmp_path, before):
    t = frozen
    folder = tmp_path / "收件"
    folder.mkdir()
    source = grant(t, "reports", folder)
    upload(t, "青石.md", BLUE)

    def accept(value, stamp):
        with writing(t.state.db) as db:
            result, row = library.put_report(
                db,
                OWNER,
                "早副本.md",
                value,
                len(value.encode()),
                source=db.get(Source, source["id"]),
                stamp=stamp,
            )
            assert result == "duplicates"
            return row.id

    accept(BLUE, NOON - 5000)
    t.now = NOON - 1
    b = upload(t, "赤木.md", RED)["entry"]["id"]
    if not before:
        assert publish(t, NOON) == 1
    assert accept(RED, NOON - 2000) == b
    if before:
        assert publish(t, NOON) == 1
    rows = call(t, "briefs", cutoff=NOON)["items"]
    (entry,) = [r for r in rows if r["excerpt"] == RED]
    assert entry["sources"] == (["manual", "reports"] if before else ["manual"])
    assert upload(t, "赤木.md", LATER)["action"] == "updated"
    assert call(t, "library/" + b)["body"] == LATER


def test_copy_move_is_atomic_and_preserves_the_source_key(frozen):
    t = frozen
    _, b = first_two(t)

    def origin():
        with t.state.db() as db:
            r = db.scalar(select(Origin).where(Origin.owner_id == OWNER, Origin.locator == "早副本.md"))
            return r.id, r.fingerprint, r.entry_id, r.created_at

    prior = origin()
    with pytest.raises(InterruptedError):
        with writing(t.state.db) as db:
            library.put_report(db, OWNER, "早副本.md", RED, len(RED.encode()))
            raise InterruptedError
    assert origin() == prior
    move(t)
    assert origin() == (*prior[:2], b, t.now)
    assert upload(t, "赤木.md", LATER)["action"] == "updated"


def test_old_copy_cannot_take_over_on_restart(paths, monkeypatch):
    monkeypatch.setattr(library, "now_ms", lambda: NOON - 1)

    def fixed(_mapper, _connection, row):
        row.created_at = NOON - 1

    event.listen(Origin, "before_insert", fixed)
    try:
        with offline(paths) as t:
            _, b = first_two(t)
            assert move(t)["id"] == b
    finally:
        event.remove(Origin, "before_insert", fixed)
    with offline(paths) as t:
        restored = call(t, "library/" + b)
        assert restored["body"] == MINE and restored["favorite"]
        new = upload(t, "早副本.md", LATER)
        assert new["action"] == "added"
        assert new["entry"]["body"] == LATER and not new["entry"]["favorite"]
        assert new["entry"]["id"] != b
