"""Equal explicit answer times never order contradictory answers by import time."""

import pytest
from library_support import call, consent, grant, launch, sync, wait
from test_research_replay import BASE, A, B, C, answer, current, export, offline, question

from app.services.research import pair
from app.tools import conversations

EIGHT = {"A": answer(8, A, "a"), "B": answer(8, B, "b")}


def put(user, src, path, mtime, *answers):
    export(path, question(), *answers, mtime=mtime)
    return wait(user, launch(user, src))


def assert_pending(user, run, count, when=8):
    row = current(user)
    assert run["state"] == "partial" and "unknown_pair" in run["stats"]["issues"]
    assert run["stats"]["missing"] == 1
    assert row["missing"] == "ambiguous" and not row["body"] and not row["excerpt"]
    assert len(row["versions"]) == count and row["sources"][0]["observed_at"] == BASE + when
    assert call(user, "library", missing=True)["total"] == 1
    assert not any(call(user, "library", q=word)["total"] for word in ("甲砂", "乙泥", "丙石"))
    return row


@pytest.mark.parametrize("order", [("A", "B"), ("B", "A"), ("AB",), ("BA",), ("A", "BA"), ("B", "AB")])
def test_cross_batch_and_joint_conflict_converge_across_restart(paths, tmp_path, order):
    path = tmp_path / "equal.json"
    export(path, question(), EIGHT["A"])
    with offline(paths) as user:
        src = grant(user, "orca_export", path)
        for i, group in enumerate(order):
            run = put(user, src, path, 100 + i, *(EIGHT[v] for v in group))
        initial = assert_pending(user, run, len(order))
        # The unchanged checkpoint also retains the warning, without another read.
        unchanged = sync(user, src, "partial")
        assert unchanged["checked"] == 0 and "unknown_pair" in unchanged["issues"]
    with offline(paths) as user:
        assert current(user) == initial
        for i, rows in enumerate(
            (
                (EIGHT["A"],),
                (EIGHT["B"],),
                (EIGHT["B"], EIGHT["A"]),
                (),
                (answer(None, B),),
                (answer(6, C),),
                (answer(9, C, complete=False),),
                (answer(4, A), answer(9, B)),
            )
        ):
            status = put(user, src, path, 200 + i, *rows)
            assert assert_pending(user, status, len(order)) == initial
        accepted = put(user, src, path, 301, answer(9, C, "c"))
        assert accepted["state"] == "done" and accepted["stats"]["updated"] == 1
        latest = current(user)
        assert latest["body"] == C and not latest["missing"]
        assert len(latest["versions"]) == len(order) + 1
        assert latest["sources"][0]["observed_at"] == BASE + 9
        assert call(user, "library", q="丙石")["total"] == 1
        for i, group in enumerate(("A", "B", "AB")):
            replay = put(user, src, path, 400 + i, *(EIGHT[v] for v in group))
            assert replay["stats"]["ignored"] == 1
            assert current(user) == latest
        assert put(user, src, path, 500, answer(9, C))["state"] == "done"
    with offline(paths) as user:
        assert current(user) == latest


@pytest.mark.parametrize(
    "when,other,expected", [(8, 8, 8), (8, 6, None), (8, None, None), (None, None, None)]
)
def test_only_a_shared_explicit_time_orders_a_conflict(when, other, expected):
    rows = [question(), answer(when, A, "a"), answer(other, B, "b"), answer(11, C, "c", complete=False)]
    messages = conversations.extract_messages(rows, "fiction", "orca", BASE + 300, pytest.fail)
    records, _, unmatched = pair(messages, "orca")
    (entry,) = records
    assert unmatched == 1 and entry.missing == "ambiguous" and not entry.body
    assert entry.answer_at == (BASE + expected if expected else 0)


def test_advancing_a_conflict_time_does_not_create_revisions(user, tmp_path):
    path = tmp_path / "newer.json"
    export(path, question(), answer(2, A), answer(4, B))
    src = grant(user, "orca_export", path)
    sync(user, src, "partial")
    for when, expected in ((8, 8), (10, 10), (8, 10)):
        run = put(user, src, path, 200 + when, answer(when, A, "a"), answer(when, B, "b"))
        assert_pending(user, run, 1, when=expected)
    assert_pending(user, put(user, src, path, 350, answer(9, A)), 1, when=10)
    assert put(user, src, path, 360, answer(11, B))["state"] == "done"
    assert current(user)["body"] == B


def test_personal_edit_and_deletion_survive_equal_clock_conflict(paths, tmp_path):
    path = tmp_path / "manual.json"
    export(path, question(), EIGHT["A"])
    with offline(paths) as user:
        src = grant(user, "orca_export", path)
        sync(user, src)
        start = current(user)
        route = "library/" + start["id"]
        edited = call(user, route, "PATCH", **consent(start), body="个人核正紫釉。", tags=["自订"])
        collision = put(user, src, path, 102, EIGHT["B"])
        assert collision["state"] == "partial"
        waiting = current(user)
        assert waiting["body"] == edited["body"] and waiting["tags"] == edited["tags"]
        assert not waiting["missing"] and len(waiting["versions"]) == 3
    with offline(paths) as user:
        for i, entry in enumerate((EIGHT["A"], EIGHT["B"])):
            assert put(user, src, path, 110 + i, entry)["state"] == "partial"
            assert current(user) == waiting
        assert put(user, src, path, 130, answer(9, C))["state"] == "done"
        fixed = current(user)
        assert fixed["body"] == edited["body"] and len(fixed["versions"]) == 4
        assert call(user, "library", q="紫釉")["total"] == 1
        assert not call(user, "library", q="丙石")["total"]
        call(user, route, "DELETE", **consent(fixed))
    with offline(paths) as user:
        for i, rows in enumerate(((EIGHT["B"],), tuple(EIGHT.values()), (answer(11, C),))):
            assert put(user, src, path, 150 + i, *rows)["stats"]["removed"] == 1
            assert not call(user, "library")["total"]


def test_conflict_invalidates_prepared_material_without_erasing_history(user, tmp_path):
    path = tmp_path / "preview.json"
    export(path, question(), EIGHT["A"])
    src = grant(user, "orca_export", path)
    sync(user, src)

    def preview(row, status=200):
        item = {"source": "research", "id": row["id"], "version": row["version"]}
        return call(user, "organizer/preview", "POST", status, items=[item])

    original = current(user)
    prepared = preview(original)
    assert prepared["materials"][0]["text"] == A
    held = assert_pending(user, put(user, src, path, 110, EIGHT["B"]), 2)
    stale = call(user, "organizer/" + prepared["id"])
    assert not stale["materials"] and not stale["can_confirm"]
    assert preview(held, 422)["error"]["code"] == "no_answer"
    history = "library/" + held["id"] + "/versions/" + original["versions"][0]["id"]
    assert call(user, history)["body"] == A
    assert put(user, src, path, 120, answer(9, C, "c"))["state"] == "done"
    assert preview(current(user))["materials"][0]["text"] == C


def test_undated_legacy_exports_can_still_be_corrected(user, tmp_path):
    path = tmp_path / "undated.json"
    export(path, question(), answer(None, A))
    src = grant(user, "orca_export", path)
    sync(user, src)
    for i, msg in enumerate((answer(None, B), answer(None, B), answer(8, B), answer(9, C))):
        assert put(user, src, path, 190 + i, msg)["state"] == "done"
        row = current(user)
        assert row["body"] == (B if i < 3 else C) and len(row["versions"]) == (2 if i < 3 else 3)


@pytest.mark.parametrize("later", [A, B, C])
def test_an_explicit_newer_tie_can_supersede_earlier_answer_and_then_resolve(user, tmp_path, later):
    path = tmp_path / "earlier.json"
    export(path, question(), answer(4, B))
    source = grant(user, "orca_export", path)
    sync(user, source)
    initial = current(user)
    held = assert_pending(user, put(user, source, path, 101, *EIGHT.values()), 2)
    assert held["id"] == initial["id"]
    assert put(user, source, path, 102, answer(9, later, "new"))["state"] == "done"
    assert current(user)["body"] == later and len(current(user)["versions"]) == 3


def test_same_answer_retransmission_first_advances_the_conflict_time(user, tmp_path):
    path = tmp_path / "same.json"
    export(path, question(), answer(2, A))
    source = grant(user, "orca_export", path)
    sync(user, source)
    assert put(user, source, path, 102, EIGHT["A"])["stats"]["duplicates"] == 1
    assert len(current(user)["versions"]) == 1
    assert put(user, source, path, 103, answer(6, B))["stats"]["ignored"] == 1
    assert_pending(user, put(user, source, path, 104, EIGHT["B"]), 2)


def test_resume_cannot_clear_a_committed_tie_warning(paths, tmp_path, monkeypatch):
    from app.services import library, scheduler
    from app.tools.documents import ReadIssue

    path = tmp_path / "paused.json"
    export(path, question(), EIGHT["A"])
    monkeypatch.setattr(scheduler, "RESEARCH_PAGE", 1)
    real = library.put_research

    def pause(db, owner, grant, record, **kwargs):
        if "玻璃" in record.title:
            raise ReadIssue("interrupted")
        return real(db, owner, grant, record, **kwargs)

    with offline(paths) as user:
        src = grant(user, "orca_export", path)
        sync(user, src)
        second = {**question(turn="T2"), "id": "q2", "text": "哪种虚构玻璃更耐热？"}
        export(
            path, question(), EIGHT["B"], second, answer(4, "玻璃样本需要复验。", "r2", "T2"), mtime=110
        )
        with monkeypatch.context() as patch:
            patch.setattr(library, "put_research", pause)
            sync(user, src, "interrupted")
        first = current(user)
        assert first["missing"] == "ambiguous" and not first["body"]
    with offline(paths) as user:
        stats = sync(user, src, "partial")
        assert "unknown_pair" in stats["issues"] and stats["added"] == 1
        assert current(user) == first
        assert call(user, "library", q="玻璃")["total"] == 1
        assert sync(user, src, "partial")["checked"] == 0
