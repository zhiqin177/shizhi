"""A retained copy catching up to its own original must not change owners."""

import time

import pytest
from library_support import call, consent, grant, sync, upload
from sqlalchemy import event, select
from test_brief_issues import NOON, publish
from test_brief_issues import timeline as timeline
from test_library import sync_report
from test_origin_reassignment import frozen as frozen
from test_report_identity import as_legacy_import
from test_research_replay import offline

from app.core.config import OWNER
from app.models.library import Origin
from app.repositories.owned import writing
from app.services import library
from app.tools.documents import MESSAGES, ReadIssue

OLD = "# 共同标题\n样本批次甲。"
NEW = "# 共同标题\n样本批次乙。"
LATER = "# 共同标题\n样本批次丙。"
PRIMARY = "原件.md"
COPY = "跟进版.md"
OTHER = "独立原件.md"


def send(t, filename, body, expected):
    result = upload(t, filename, body)
    assert result["action"] == expected
    return result["entry"]


def decide(t, item, *, body=False):
    patch = {"body": "本人另行核定的文字。"} if body else {}
    return call(
        t,
        "library/" + item["id"],
        "PATCH",
        **consent(item),
        title="本人核定题名",
        favorite=True,
        **patch,
    )


def source_record(t):
    with t.client.app.state.db() as db:
        row = db.scalars(select(Origin).where(Origin.owner_id == OWNER, Origin.locator == COPY)).one()
        return row.id, row.fingerprint, row.entry_id, row.created_at


@pytest.mark.parametrize("other_first", [True, False])
@pytest.mark.parametrize("inbox", [False, True], ids=["manual", "reports"])
@pytest.mark.parametrize("personal", ["other_title", "other_body", "original_body"])
@pytest.mark.parametrize("tied", [False, True], ids=["ordinary", "same_ms"])
def test_copy_keeps_original_among_equal_texts(
    paths, tmp_path, monkeypatch, other_first, inbox, personal, tied
):
    if tied:
        fixed = time.time_ns()
        monkeypatch.setattr(time, "time_ns", lambda: fixed)
    box = tmp_path / "收件"
    box.mkdir()
    with offline(paths) as t:
        if other_first:
            other = send(t, OTHER, NEW, "added")
        base = send(t, PRIMARY, OLD, "added")
        key = base["id"]
        route = "library/" + key
        if inbox:
            src = grant(t, "reports", box)
            sync_report(t, src, box / COPY, 2, OLD, "duplicates")
        else:
            assert send(t, COPY, OLD, "duplicates")["id"] == key
        if not other_first:
            other = send(t, OTHER, NEW, "added")
        if personal == "original_body":
            decide(t, call(t, route), body=True)
        else:
            other = decide(t, other, body=personal == "other_body")
        before = send(t, PRIMARY, NEW, "updated")
        assert before["id"] == key != other["id"]
        trace = source_record(t)
        assert trace[2] == key
        if inbox:
            sync_report(t, src, box / COPY, 4, NEW, "duplicates")
        else:
            assert send(t, COPY, NEW, "duplicates")["id"] == key
        after = call(t, route)
        assert source_record(t)[:3] == trace[:3]
        assert call(t, "library/" + other["id"]) == other
        assert after == dict(
            before,
            version=before["version"] + 1,
            updated_at=after["updated_at"],
            sources=after["sources"],
        )
        assert {s["locator"] for s in after["sources"]} == {PRIMARY, COPY}
        call(t, route + "/evidence", version=before["version"], status=409)
        (raw,) = (v["id"] for v in before["versions"] if v["reason"] == "update")
        proof = call(t, route + "/evidence", edition_id=raw, version=after["version"])
        assert {s["locator"] for s in proof["sources"] if s["relation"] == "supports"} == {
            PRIMARY,
            COPY,
        }
        assert call(t, route + "/versions/" + raw)["body"] == NEW
        current = call(t, route + "/evidence")
        supported = personal != "original_body"
        assert all((s["relation"] == "supports") == supported for s in current["sources"])
        if inbox:
            hits = call(t, "library", q="样本批次乙", source="reports")["items"]
            assert [h["id"] for h in hits] == ([key] if supported else [])
    with offline(paths) as t:
        assert call(t, route) == after
        assert call(t, route + "/evidence") == current
        if inbox:
            stamp = sync_report(t, src, box / COPY, 8, NEW, "duplicates")
            sync_report(t, src, box / COPY, 6, LATER, "ignored")
            replay = call(t, route)
            assert replay == dict(
                after,
                sources=[
                    dict(s, observed_at=stamp) if s["locator"] == COPY else s for s in after["sources"]
                ],
            )
        else:
            assert send(t, COPY, NEW, "duplicates") == after
        assert call(t, "library/" + other["id"]) == other
        assert call(t, "library")["total"] == 2


@pytest.mark.parametrize("delta", [-1, 0, 1])
def test_copy_association_uses_receipt_not_file_time(frozen, tmp_path, delta):
    t = frozen
    box = tmp_path / "收件"
    box.mkdir()
    src = grant(t, "reports", box)
    send(t, OTHER, NEW, "added")
    base = send(t, PRIMARY, OLD, "added")
    sync_report(t, src, box / COPY, 2, OLD, "duplicates")
    decide(t, call(t, "library/" + base["id"]))
    before = send(t, PRIMARY, NEW, "updated")
    first = source_record(t)
    if delta >= 0:
        assert publish(t, NOON) == 1
    t.now = NOON + delta
    stamp = sync_report(t, src, box / COPY, 4, NEW, "duplicates")
    assert stamp < NOON
    assert source_record(t) == (*first[:3], t.now)
    if delta < 0:
        assert publish(t, NOON) == 1
    items = call(t, "briefs", cutoff=NOON)["items"]
    assert len(items) == 2
    by_title = {item["title"]: item["sources"] for item in items}
    assert by_title["共同标题"] == ["manual"]
    assert by_title["本人核定题名"] == (["manual", "reports"] if delta < 0 else ["manual"])
    t.now += 1000
    sync_report(t, src, box / COPY, 8, NEW, "duplicates")
    assert source_record(t) == (*first[:3], NOON + delta)
    assert call(t, "briefs", cutoff=NOON)["items"] == items
    assert call(t, "library/" + base["id"])["versions"] == before["versions"]


def test_legacy_collision_and_personal_text_are_not_a_catch_up(user):
    low, high = "额定功率为 5 mW。", "额定功率为 5 MW。"
    base = send(user, PRIMARY, low, "added")
    send(user, COPY, low, "duplicates")
    as_legacy_import(user, base["id"])
    route = "library/" + base["id"]
    saved = call(user, route, "PATCH", **consent(call(user, route)), body=high, favorite=True)
    assert send(user, COPY, low, "duplicates") == saved
    fork = send(user, COPY, high, "added")
    assert fork["id"] != base["id"] and not fork["corrected"] and not fork["favorite"]
    assert fork["body"] == high and len(fork["versions"]) == 1
    kept = call(user, route)
    assert kept["versions"] == saved["versions"] and kept["favorite"]
    assert [o["locator"] for o in kept["sources"]] == [PRIMARY]
    assert call(user, route + "/evidence")["sources"][0]["relation"] != "supports"


SECOND = "另一独立份.md"
UNRELATED = "同批可独立收取的研究材料。"


def equal_targets(t, other_first, *, legacy=False):
    if other_first:
        other = send(t, OTHER, NEW, "added")
    send(t, SECOND, LATER, "added")
    if not other_first:
        other = send(t, OTHER, NEW, "added")
    if legacy:
        as_legacy_import(t, other["id"])
    second = send(t, SECOND, NEW, "updated")
    return decide(t, other, body=True), second


def assert_unchanged(t, rows):
    for row in rows:
        assert call(t, "library/" + row["id"]) == row


@pytest.mark.parametrize("moved", [False, True], ids=["new", "fork"])
@pytest.mark.parametrize("other_first", [False, True])
def test_ambiguous_manual_copy_is_rejected_until_unique(paths, moved, other_first):
    with offline(paths) as t:
        parents = []
        if moved:
            send(t, PRIMARY, OLD, "added")
            parents.append(send(t, COPY, OLD, "duplicates"))
        other, second = equal_targets(t, other_first)
        saved = [*parents, other, second]
        error = upload(t, COPY, NEW, status=422)["error"]
        assert error["code"] == "ambiguous_report"
        assert error["message"] == MESSAGES["ambiguous_report"] and other["body"] not in str(error)
        assert call(t, "library")["total"] == len(saved)
        assert_unchanged(t, saved)
    with offline(paths) as t:
        assert_unchanged(t, saved)
        assert send(t, OTHER, NEW, "duplicates") == other
        if moved:
            assert send(t, COPY, OLD, "duplicates") == parents[0]
        changed = send(t, OTHER, LATER, "updated")
        assert changed["id"] == other["id"] and changed["favorite"] and changed["body"] == other["body"]
        received = send(t, COPY, NEW, "duplicates")
        assert received["id"] == second["id"] and received["versions"] == second["versions"]
        assert not received["favorite"] and not received["corrected"]
        assert send(t, COPY, NEW, "duplicates") == received


@pytest.mark.parametrize("moved", [False, True], ids=["new", "fork"])
@pytest.mark.parametrize("other_first", [False, True])
def test_inbox_continues_and_retries_only_unresolved_copy(paths, tmp_path, moved, other_first):
    box = tmp_path / "临时收件"
    box.mkdir()
    with offline(paths) as t:
        src = grant(t, "reports", box)
        parents = []
        if moved:
            base = send(t, PRIMARY, OLD, "added")
            sync_report(t, src, box / COPY, 2, OLD, "duplicates")
            parents.append(call(t, "library/" + base["id"]))
            old_trace = source_record(t)
        other, second = equal_targets(t, other_first)
        saved = [*parents, other, second]
        (box / COPY).write_text(NEW, encoding="utf-8")
        (box / "附录.md").write_text(UNRELATED, encoding="utf-8")
        stats = sync(t, src, "partial")
        assert stats["issues"] == ["ambiguous_report"] and stats["failed"] == 1
        assert stats["added"] == 1 and stats["duplicates"] == 0
        assert_unchanged(t, saved)
        assert call(t, "library")["total"] == len(saved) + 1
        assert call(t, "library", q="同批可独立", source="reports")["total"] == 1
        assert not call(t, "library", q="样本批次乙", source="reports")["total"]
        if moved:
            assert source_record(t) == old_trace
    with offline(paths) as t:
        assert_unchanged(t, saved)
        assert send(t, OTHER, LATER, "updated")["id"] == other["id"]
        # No file rewrite: ambiguity must not consume the input signature.
        stats = sync(t, src)
        assert stats["checked"] == stats["duplicates"] == 1 and stats["added"] == 0
        assert source_record(t)[2] == second["id"]
        (hit,) = call(t, "library", q="样本批次乙", source="reports")["items"]
        assert hit["id"] == second["id"] and not hit["corrected"] and not hit["favorite"]
        assert sync(t, src)["checked"] == 0


@pytest.mark.parametrize("moved", [False, True], ids=["new", "fork"])
@pytest.mark.parametrize("legacy", [False, True])
def test_ambiguous_item_has_no_writes_even_if_caught_inside_transaction(user, moved, legacy):
    saved = []
    if moved:
        send(user, PRIMARY, OLD, "added")
        saved.append(send(user, COPY, OLD, "duplicates"))
        old_trace = source_record(user)
    saved.extend(equal_targets(user, True, legacy=legacy))
    with writing(user.state.db) as db:
        conn = db.connection().connection.driver_connection
        count = conn.total_changes
        flushes = []
        event.listen(db, "before_flush", lambda *_: flushes.append(True))
        with pytest.raises(ReadIssue) as exc:
            library.put_report(db, OWNER, COPY, NEW, len(NEW.encode()))
        assert exc.value.code == "ambiguous_report"
        assert not flushes and not db.new and not db.dirty and not db.deleted
        assert conn.total_changes == count
        action, _ = library.put_report(db, OWNER, "独立附录.md", UNRELATED, len(UNRELATED.encode()))
        assert action == "added"
    assert_unchanged(user, saved)
    assert call(user, "library")["total"] == len(saved) + 1
    if moved:
        assert source_record(user) == old_trace


def test_unrelated_owner_and_removal_do_not_create_or_bypass_ambiguity(user):
    with writing(user.state.db) as db:
        library.put_report(db, "unrelated", OTHER, NEW, len(NEW.encode()))
    base = send(user, OTHER, NEW, "added")
    assert send(user, "同文留本.md", NEW, "duplicates")["id"] == base["id"]
    removed = send(user, COPY, OLD, "added")
    call(user, "library/" + removed["id"], "DELETE", **consent(removed))
    send(user, SECOND, LATER, "added")
    send(user, SECOND, NEW, "updated")
    assert send(user, COPY, NEW, "removed") is None
    assert call(user, "library")["total"] == 2
