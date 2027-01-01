"""Read-only projections over synthetic, already completed organizer records."""

import pytest
from library_support import call, consent, grant, sync, user_message
from sqlalchemy import delete, select
from test_daily_provenance import article, ingest, preview, prior_key
from test_daily_provenance import save as bookmark
from test_preferences import save, toggle
from test_research_replay import answer, export

from app.core.config import OWNER
from app.models.insights import Article, ArticleOrigin
from app.models.library import Entry, Origin
from app.models.organizer import OrganizerItem, OrganizerRun
from app.models.tables import Audit
from app.repositories.owned import writing
from app.schemas.contracts import State
from app.schemas.organizer import Note
from app.services.organizer import current_notes
from app.services.research import digest

LABEL = "如何比较" + "甲" * 146 + "…" + "乙" * 148 + "？"
LONG = LABEL.replace("…", "河谷试片")
OTHER = LABEL.replace("…", "高原试片")
ANSWER = "陶土样本应当在相同的温度条件下进行对照试验。"
REVISED = "异地烧制的陶土需要另行测量再来复查。"


def saved_note(t, run, *, label="旧稿核对", lens="research"):
    # Only the local preview creates its normal selection record. Stand in
    # for an already saved note, without confirming or dispatching anything.
    with writing(t.state.db) as db:
        record = db.get(OrganizerRun, run["id"])
        assert record.state == State.WAITING and record.approved_at is None
        record.state = State.DONE
        record.finished_at = record.created_at
        items = db.scalars(
            select(OrganizerItem)
            .where(OrganizerItem.run_id == record.id)
            .order_by(OrganizerItem.position)
        )
        for item, material in zip(items, run["materials"], strict=True):
            item.note = Note(
                ref=material["ref"],
                lens=lens,
                theme="样本",
                headline=label,
                summary="对照当时的测试条件。",
                why="回看范围。",
                check="核对样本。",
                quote=material["text"][:12],
            ).model_dump()
    assert not t.state.accounts.calls
    assert call(t, "organizer/" + run["id"])["state"] == "done"
    return run["id"]


@pytest.fixture(params=["orca_export", "grok_export"])
def collect(t, request, monkeypatch):
    # The home cutoff is fixed by the scheduler fixture. A wall-clock import
    # would eventually fall after it and make every provenance check vacuous.
    stored_at = t.now - 1000
    monkeypatch.setattr("time.time_ns", lambda: stored_at * 1_000_000)
    path = t.folder / "陶土.json"
    date = t.now - 3000
    source = None
    serial = 0

    def write(text, reply=ANSWER, when=2):
        nonlocal source, serial
        serial += 1
        q = user_message(text, id="q", session_id="fiction", timestamp=date)
        a = answer(when, reply, f"answer{serial}")
        a["timestamp"] = date + when
        export(path, q, a, mtime=serial + 100)
        if not source:
            source = grant(t, request.param, path)
        stats = sync(t, source, "partial" if len(text) > 300 else "done")
        (item,) = call(t, "library")["items"]
        return item, stats

    yield write
    assert not t.state.accounts.calls


def note_for(t, item, **options):
    pick = dict(source="research", id=item["id"], version=item["version"])
    run = call(t, "organizer/preview", "POST", items=[pick])
    return saved_note(t, run, **options)


def finding(t):
    (item,) = call(t, "home")["findings"]
    return item


def test_future_import_stays_out_until_its_exact_recording_time(t, collect):
    first, _ = collect(LABEL)
    note_for(t, first)
    t.now -= 1001
    assert not call(t, "home")["findings"]
    t.now += 1
    assert finding(t)["note"]["headline"] == "旧稿核对"


@pytest.mark.parametrize("case", ["anchor", "middle", "answer"])
def test_old_note_cannot_follow_a_revised_question(t, collect, case):
    first, _ = collect(LABEL if case == "anchor" else LONG)
    run = note_for(t, first)
    assert finding(t)["note"]["headline"] == "旧稿核对"
    updated, stats = collect(
        OTHER if case == "middle" else LONG,
        REVISED if case == "answer" else ANSWER,
        2 if case == "anchor" else 4,
    )
    assert first["id"] == updated["id"] and first["title"] == updated["title"]
    assert updated["version"] > first["version"]
    assert stats["duplicates" if case == "anchor" else "updated"] == 1
    stale = call(t, "organizer/" + run)
    assert stale["state"] == "fallback" and not stale["materials"] and not stale["summary"]
    view = finding(t)
    assert view["answer"] == (REVISED if case == "answer" else ANSWER)
    assert not view["note"] and not view["model"] and not call(t, "home")["prepared"]


def test_hidden_middle_change_must_not_inherit_an_old_exclusion(t, collect):
    first, _ = collect(LONG)
    note_for(t, first, lens="noise")
    assert not call(t, "home")["findings"]
    collect(OTHER, when=4)
    assert finding(t)["answer"] == ANSWER


def test_metadata_only_and_replay_preserve_same_evidence(t, collect):
    first, _ = collect(LONG)
    run = note_for(t, first)
    original = finding(t)["note"]
    for when in (2, 4):
        replay, stats = collect(LONG, when=when)
        assert replay["version"] == first["version"] and stats["duplicates"] == 1
        assert finding(t)["note"] == original
    save(t, prefer=["陶土"])
    assert finding(t)["note"] == original
    toggle(t, True)
    assert finding(t)["note"] == original
    route = "library/" + first["id"]
    item = first
    for patch in ({"favorite": True}, {"tags": ["原料"]}, {"favorite": False}, {"tags": []}):
        item = call(t, route, "PATCH", **consent(item), **patch)
        assert finding(t)["note"] == original
    assert call(t, "organizer/" + run)["state"] == "fallback"
    call(t, route, "DELETE", **consent(item))
    assert not call(t, "home")["findings"] and not call(t, "home")["prepared"]


def test_revision_after_metadata_and_current_replacement(t, collect):
    old, _ = collect(LONG)
    note_for(t, old)
    route = "library/" + old["id"]
    call(t, route, "PATCH", **consent(old), favorite=True)
    middle, _ = collect(OTHER, when=4)
    assert not finding(t)["note"]
    note_for(t, middle, label="新版核对")
    assert finding(t)["note"]["headline"] == "新版核对"
    call(t, route, "PATCH", **consent(middle), tags=["样本"])
    assert finding(t)["note"]["headline"] == "新版核对"
    latest, _ = collect(LONG, when=6)
    assert latest["version"] > middle["version"]
    assert not finding(t)["note"]


def test_revised_then_relabelled_without_preview_record(t, collect, monkeypatch):
    monkeypatch.setattr("time.time_ns", lambda: (t.now - 1000) * 1_000_000)
    collect(LONG)
    revised, _ = collect(OTHER, when=4)
    run = note_for(t, revised)
    with writing(t.state.db) as db:
        db.execute(delete(Audit).where(Audit.job_id == run, Audit.result == "preview"))
    assert finding(t)["note"]
    call(t, "library/" + revised["id"], "PATCH", tags=["复查"], **consent(revised))
    assert finding(t)["note"]
    collect(LONG, when=6)
    assert not finding(t)["note"]


def test_matching_origins_only_resolve_once_and_must_belong_to_the_entry(t, collect):
    first, _ = collect(LONG)
    note_for(t, first)
    call(t, "library/" + first["id"], "PATCH", tags=["样本"], **consent(first))
    with writing(t.state.db) as db:
        original = db.scalar(select(Origin))
        copy = Origin(
            owner_id=OWNER,
            entry_id=original.entry_id,
            kind=original.kind,
            observed_at=original.observed_at,
            fingerprint=digest("duplicate"),
            locator="另一份",
            digest=original.digest,
        )
        db.add(copy)
    assert finding(t)["note"]
    with writing(t.state.db) as db:
        for row in db.scalars(select(Origin)):
            if row.locator == "另一份":
                row.owner_id = "another"
            else:
                row.digest = digest("different")
    assert not finding(t)["note"]


@pytest.mark.parametrize("legacy", [False, True])
def test_favourite_after_a_revision_requires_a_provable_preview(t, collect, legacy):
    collect(LONG)
    revised, _ = collect(OTHER, when=4)
    run = note_for(t, revised)
    if legacy:
        with writing(t.state.db) as db:
            db.execute(delete(Audit).where(Audit.job_id == run, Audit.result == "preview"))
    call(t, "library/" + revised["id"], "PATCH", favorite=True, **consent(revised))
    assert bool(finding(t)["note"]) == (not legacy)
    collect(LONG, when=6)
    assert not finding(t)["note"]


@pytest.mark.parametrize("kind", ["orca_export", "grok_export"])
@pytest.mark.parametrize("legacy", [False, True])
def test_one_preview_keeps_only_its_unchanged_members(t, kind, legacy, monkeypatch):
    # All storage writes share a millisecond; only actual source times advance.
    monkeypatch.setattr("time.time_ns", lambda: (t.now - 1000) * 1_000_000)
    path = t.folder / "批量.json"

    def write(second):
        rows = []
        for i, length in enumerate([600, 12000, 12000, 300]):
            at = t.now - 5000 + i
            middle = "中" * (length - 300) + ("乙" if second and i == 2 else "甲")
            text = LABEL.replace("…", middle) if i != 3 else LONG if second else LABEL
            turn = f"T{i}"
            rows.append(user_message(text, turn, id=f"q{i}", session_id="fiction", timestamp=at))
            a = answer(2, ANSWER + f"分组{i}。", f"a{i}", turn)
            a["timestamp"] = at + (200 if second and i == 2 else 100)
            rows.append(a)
        export(path, *rows, mtime=101 + second)

    write(False)
    source = grant(t, kind, path)
    assert sync(t, source, "partial")["added"] == 4
    cards = sorted(call(t, "library")["items"], key=lambda card: card["published_at"])
    picks = [dict(source="research", id=c["id"], version=c["version"]) for c in cards]
    run = saved_note(t, call(t, "organizer/preview", "POST", items=picks))
    if legacy:
        # Simulate a retained note without the optional local operation trail.
        with writing(t.state.db) as db:
            db.execute(delete(Audit).where(Audit.job_id == run, Audit.result == "preview"))
    for i, patch in enumerate(
        [{"favorite": True}, {"tags": ["样本"]}, {"tags": ["旧版"]}, {"favorite": True}]
    ):
        call(t, "library/" + cards[i]["id"], "PATCH", **patch, **consent(cards[i]))
    write(True)
    stats = sync(t, source, "partial")
    assert stats["updated"] == 1 and stats["duplicates"] == 3
    with t.state.db() as db:
        records = {row.id: row for row in db.scalars(select(Entry))}
        notes = current_notes(db, OWNER, records)
        assert {key: note.ref for key, (note, _) in notes.items()} == {
            cards[0]["id"]: "R1",
            cards[1]["id"]: "R2",
        }
    assert not t.state.accounts.calls


def test_bookmarked_daily_keeps_its_note_until_the_delivery_is_removed(t):
    _, _, entry = ingest(t)
    item = article(t)
    saved_note(t, preview(t, item), lens="benchmark")
    bookmark(t, item)
    route = "library/" + entry["id"]
    patched = call(t, route, "PATCH", tags=["样本"], favorite=True, **consent(entry))
    assert call(t, "home")["daily"][0]["note"]["headline"] == "旧稿核对"
    call(t, route, "DELETE", **consent(patched))
    home = call(t, "home")
    assert not home["daily"] and not home["prepared"]
    assert not t.state.accounts.calls


@pytest.mark.parametrize("change", ["unchanged", "legacy", "withdraw", "condition", "legacy_condition"])
def test_daily_note_requires_a_supported_current_excerpt(t, change):
    _, _, entry = ingest(t)
    item = article(t)
    if change.startswith("legacy"):
        with writing(t.state.db) as db:
            row = db.get(Article, item["id"])
            row.fingerprint = prior_key(row)
    key = saved_note(t, preview(t, item), lens="benchmark")
    assert call(t, "home")["daily"][0]["note"]
    if change.endswith("condition"):
        with writing(t.state.db) as db:
            original = db.get(Entry, entry["id"])
            assert "同一手机" in original.body
            original.body = original.body.replace("同一手机", "其他环境")
    elif change == "withdraw":
        with writing(t.state.db) as db:
            db.scalar(select(ArticleOrigin)).current = False
    valid = change in {"unchanged", "legacy"}
    view = call(t, "organizer/" + key)
    assert bool(view["materials"]) == valid
    with t.state.db() as db:
        row = db.get(Article, item["id"])
        notes = current_notes(db, OWNER, {row.id: row})
        assert bool(notes) == valid
    home = call(t, "home")
    assert bool(home["prepared"]) == valid
    assert not t.state.accounts.calls
