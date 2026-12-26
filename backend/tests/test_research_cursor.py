"""Older intent and export parsing rules must not shift a resumed question offset."""

import pytest
from library_support import answer_message, call, consent, grant, sync, user_message, write_export
from test_research_replay import offline

from app.models.library import Source
from app.repositories.owned import writing
from app.services import library, scheduler
from app.services.research import digest, pair
from app.tools import conversations
from app.tools.documents import ReadIssue


@pytest.mark.parametrize("legacy_qa", [1, 2, 3, 4], ids=["qa1", "qa2", "qa3", "qa4"])
@pytest.mark.parametrize(
    ("previous_skip", "current_skip"),
    [(None, 0), (0, None), (0, 1), (None, None)],
    ids=["shorter", "longer", "same-count-new-order", "same-order"],
)
def test_old_filtered_offset_cannot_skip_research(
    paths, tmp_path, monkeypatch, previous_skip, current_skip, legacy_qa
):
    titles = [f"树种{i}是否耐寒？" for i in range(5)]
    rows = [
        msg
        for i, title in enumerate(titles)
        for msg in (user_message(title, str(i)), answer_message(f"耐寒样本{i}。", str(i)))
    ]
    path = write_export(tmp_path / "frozen.json", rows)
    monkeypatch.setattr(scheduler, "RESEARCH_PAGE", 2)
    real_pair = scheduler.pair

    def classify(*args, **kwargs):
        records, filtered, unmatched = real_pair(*args, **kwargs)
        kept = [row for row in records if skip is None or row.title != titles[skip]]
        return kept, filtered + len(records) - len(kept), unmatched

    monkeypatch.setattr(scheduler, "pair", classify)
    real_put = library.put_research
    attempts = []

    def interrupt(*args, **kwargs):
        attempts.append(real_put(*args, **kwargs))
        if len(attempts) == 4:
            raise ReadIssue("interrupted")
        return attempts[-1]

    skip = previous_skip
    with offline(paths) as user:
        source = grant(user, "orca_export", path)
        with monkeypatch.context() as patch:
            patch.setattr(library, "put_research", interrupt)
            sync(user, source, "interrupted")
        key = digest("orca_export", path.name)
        with writing(user.client.app.state.db) as db:
            record = db.get(Source, source["id"])
            mark = record.checkpoint[key]
            assert mark["next"] == 2
            # Accepted counts can shift after changes to question filtering,
            # JSONL parsing, or grouping conflicts by request or message ID.
            legacy = {name: mark[name] for name in ("signature", "grant", "next")}
            record.checkpoint = {**record.checkpoint, key: {"qa": legacy_qa, **legacy}}

        received = {r["title"]: r for r in call(user, "library")["items"]}
        assert len(received) == 2
        excluded = titles[current_skip] if current_skip is not None else None
        retained = [r for title, r in received.items() if title != excluded]
        original = retained[0]
        route = "library/" + original["id"]
        call(user, route, "PATCH", **consent(original), body="个人核正记录。")
        edited = call(user, route)
        removed = None
        if len(retained) == 2:
            obsolete = retained[1]
            call(user, "library/" + obsolete["id"], "DELETE", **consent(obsolete))
            removed = obsolete["title"]

    expected = set(received) | {title for i, title in enumerate(titles) if i != current_skip}
    expected.discard(removed)
    skip = current_skip
    with offline(paths) as user:
        assert sync(user, source)["checked"] == 1
        assert call(user, route) == edited
        page = call(user, "library")
        assert {row["title"] for row in page["items"]} == expected
        assert page["total"] == len(expected)

    def no_reread(*_):
        pytest.fail("A finished export must keep its signature across restart")

    with offline(paths) as user:
        monkeypatch.setattr(conversations, "read_bytes", no_reread)
        assert sync(user, source)["checked"] == 0
        assert call(user, "library") == page


@pytest.mark.parametrize("kind", ["orca_export", "grok_export"])
@pytest.mark.parametrize("same_message", [True, False])
def test_qa3_offset_after_conflicting_request_keeps_later_questions(
    paths, tmp_path, monkeypatch, kind, same_message
):
    prompt = "如何比较" + "甲" * 160 + "升" + "乙" * 450 + "？"
    rows = [
        user_message("树种为什么耐寒？", "before"),
        answer_message("树皮证据。", "before"),
        user_message(prompt, "shared", id="left"),
        user_message(prompt.replace("升", "降"), "shared", id="left" if same_message else "right"),
        answer_message("不能分派的回答。", "shared"),
    ]
    for i in range(3):
        rows.extend(
            (user_message(f"样品{i}是否耐热？", str(i)), answer_message(f"陶土证据{i}。", str(i)))
        )
    path = write_export(tmp_path / "group.json", rows)
    key = digest(kind, path.name)
    # Keep the actual grouped records in the database and vary only the saved offset.
    # v3 counted both prompts. The new group occupies one pending slot or none.
    prefix = 2 if same_message else 1
    monkeypatch.setattr(scheduler, "RESEARCH_PAGE", prefix)
    put = library.put_research

    def stop_after_group(db, owner, source, entry, **kwargs):
        if entry.title == "样品0是否耐热？":
            raise ReadIssue("interrupted")
        return put(db, owner, source, entry, **kwargs)

    with offline(paths) as user:
        source = grant(user, kind, path)
        with monkeypatch.context() as patch:
            patch.setattr(library, "put_research", stop_after_group)
            assert sync(user, source, "interrupted")["added"] == prefix
        with writing(user.client.app.state.db) as db:
            row = db.get(Source, source["id"])
            mark = row.checkpoint[key]
            assert mark["next"] == prefix
            row.checkpoint = {**row.checkpoint, key: {**mark, "qa": 3, "next": 3}}

    with offline(paths) as user:
        result = sync(user, source, "partial")
        assert result["added"] == 3 and not result["updated"]
        assert "unknown_pair" in result["issues"]
        assert call(user, "library", q="不能分派")["total"] == 0
        for i in range(3):
            assert call(user, "library", q=f"陶土证据{i}")["total"] == 1
        page = call(user, "library")
        assert page["total"] == prefix + 3
    with offline(paths) as user:
        assert sync(user, source, "partial")["checked"] == 0
        assert call(user, "library") == page


def seed_qa4(user, kind, path, offset, *parts):
    """Persist a v4 prefix under the same grant and unchanged export signature."""
    source = grant(user, kind, path)
    key = digest(kind, path.name)
    signature, stamp = conversations.signature(path)
    origin = kind.split("_")[0]
    state = {}
    accepted = []
    for rows in parts:
        messages = conversations.extract_messages(rows, key, origin, stamp, pytest.fail)
        entries, _, _ = pair(messages, origin, state=state)
        accepted.extend(entries)
    assert len(accepted) == offset
    # Seed the last visible version for each v4 identity. Today's importer
    # would reject the old overwrite of one message by a different prompt.
    visible = {(r.thread, r.explicit_request, r.turn): r for r in accepted}
    with writing(user.client.app.state.db) as db:
        record = db.get(Source, source["id"])
        for entry in visible.values():
            library.put_research(db, record.owner_id, record, entry)
        mark = {"qa": 4, "signature": signature, "grant": record.version, "next": offset}
        record.checkpoint = {key: mark, "gaps": {key: ["unknown_pair"]}}
    return source


@pytest.mark.parametrize("split", [False, True], ids=["same-page", "cross-page"])
@pytest.mark.parametrize("kind", ["orca_export", "grok_export"])
@pytest.mark.parametrize("decision", ["edit", "delete", "untouched"])
def test_qa4_offset_after_conflicting_message_keeps_explicit_request(
    paths, tmp_path, monkeypatch, kind, decision, split
):
    rows = [
        user_message("树种为什么耐寒？", "before"),
        answer_message("树皮证据。", "before"),
        user_message("如何核对左？", "", id="q"),
        user_message("如何核对右？", "", id="q"),
        # The first question after the group has a request ID equal to the message ID.
        user_message("陶土是否耐热？", "q", id="other"),
        answer_message("独立陶土证据。", "q"),
        user_message("海水为何有盐？", "last"),
        answer_message("海盐证据。", "last"),
    ]
    rows = [dict(row, session_id="t", timestamp=1_740_000_000_000) for row in rows]
    path = write_export(tmp_path / "messages.json", rows)
    with offline(paths) as user:
        # v4 counted the two prompts separately even though they updated one entry.
        source = seed_qa4(user, kind, path, 3, rows[:3], rows[3:4])
        (target,) = call(user, "library", q="核对右")["items"]
        assert target["missing"] == "unlinked"
        route = "library/" + target["id"]
        if decision == "delete":
            call(user, route, "DELETE", **consent(target))
        elif decision == "edit":
            call(user, route, "PATCH", **consent(target), body="个人核正。", favorite=True)

    if split:
        # Place one copy on each side of the export page boundary.
        monkeypatch.setattr(conversations, "EXPORT_PAGE_ROWS", 3)
    with offline(paths) as user:
        result = sync(user, source, "partial")
        assert result["added"] == 2 and "unknown_pair" in result["issues"]
        (independent,) = call(user, "library", q="独立陶土证据")["items"]
        assert independent["title"] == "陶土是否耐热？"
        assert not independent["favorite"] and not independent["corrected"]
        assert call(user, "library", q="海盐证据")["total"] == 1
        page = call(user, "library")
        assert page["total"] == (3 if decision == "delete" else 4)
        if decision == "delete":
            call(user, route, status=404)
        elif decision == "edit":
            edited = call(user, route)
            assert edited["body"] == "个人核正。" and edited["favorite"]
        else:
            assert not call(user, route)["body"]

    with offline(paths) as user:
        monkeypatch.setattr(conversations, "read_bytes", lambda *_: pytest.fail("Unexpected reread"))
        assert sync(user, source, "partial")["checked"] == 0
        assert call(user, "library") == page


def test_qa4_collapsed_repeated_message_rechecks_both_dated_answers(paths, tmp_path):
    question = user_message("如何比较青泥？", "", id="q")
    rows = [
        question,
        answer_message("青泥初版。", "", id="a"),
        question,
        answer_message("青泥新版。", "", id="b"),
        user_message("海水为何有盐？", "q", id="other"),
        answer_message("海盐证据。", "q"),
        user_message("树种为什么耐寒？", "last"),
        answer_message("树皮证据。", "last"),
    ]
    rows = [dict(row, session_id="t", timestamp=1_740_000_000_000 + i) for i, row in enumerate(rows)]
    path = write_export(tmp_path / "dated.json", rows)
    with offline(paths) as user:
        # v4 dropped the second prompt before pairing. Its two answers looked
        # ambiguous, and the following explicit request occupied position two.
        source = seed_qa4(user, "orca_export", path, 2, rows[:2] + rows[3:6])
        (old,) = call(user, "library", q="青泥")["items"]
        assert old["missing"] == "ambiguous"

    with offline(paths) as user:
        result = sync(user, source)
        assert result["added"] == 1 and result["updated"] == 2
        route = "library/" + old["id"]
        current = call(user, route)
        assert current["body"] == "青泥新版。"
        assert {call(user, route + "/versions/" + v["id"])["body"] for v in current["versions"]} == {
            "",
            "青泥初版。",
            "青泥新版。",
        }
        assert call(user, "library", q="海盐证据")["total"] == 1
        assert call(user, "library", q="树皮证据")["total"] == 1
