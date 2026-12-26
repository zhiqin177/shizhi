"""Request IDs and message IDs may be identical in an authorized export."""

from dataclasses import replace

import pytest
from library_support import answer_message, call, consent, grant, project, sync, upload, user_message
from sqlalchemy import select
from test_research_replay import BASE, A, B, export, offline

from app.core.config import OWNER
from app.models.library import Edition, Entry, Origin, ProjectLink, Source, Suppression
from app.repositories.owned import writing
from app.services import library
from app.services.research import Research, digest, pair
from app.tools import conversations

FIRST = "如何比较" + "甲" * 146 + "升" + "乙" * 448 + "？"
SECOND = FIRST.replace("升", "降")
SHORT = "为何海水有盐分？"


def question(text=FIRST, request="r", ref="q", thread="one"):
    return user_message(text, request, id=ref, session_id=thread, timestamp=BASE)


def answer(request="r", text=A, thread="one"):
    return answer_message(text, request, id="a" + request, session_id=thread, timestamp=BASE + 4)


def entries(user):
    return {item["id"]: call(user, "library/" + item["id"]) for item in call(user, "library")["items"]}


def decide(user, item, delete):
    route = "library/" + item["id"]
    if delete:
        call(user, route, "DELETE", **consent(item))
    else:
        call(user, route, "PATCH", **consent(item), body="个人核正。", favorite=True)


@pytest.mark.parametrize("kind", ["orca_export", "grok_export"])
@pytest.mark.parametrize("delete", [False, True])
def test_conflict_replay_and_single_answer_are_one_request(paths, tmp_path, kind, delete):
    path = tmp_path / "conflict.json"
    left, right = question(), question(SECOND)
    export(path, left, right)
    with offline(paths) as user:
        src = grant(user, kind, path)
        assert "unknown_pair" in sync(user, src, "partial")["issues"]
        (item,) = entries(user).values()
        assert item["missing"] == "ambiguous" and not item["body"]
        assert len(item["versions"]) == 1
        export(path, right, left, mtime=102)
        assert sync(user, src, "partial")["duplicates"] == 1
        assert entries(user) == {item["id"]: item}
        decide(user, item, delete)
    with offline(paths) as user:
        export(path, left, answer(), question(SHORT, "q", "z"), answer("q", B), mtime=104)
        stats = sync(user, src, "partial")
        assert stats["added"] == 1 and stats["removed" if delete else "updated"] == 1
        rows = entries(user)
        if not delete:
            original = rows.pop(item["id"])
            assert original["body"] == "个人核正。" and original["favorite"]
        (short,) = rows.values()
        assert short["title"] == SHORT and short["body"] == B and not short["corrected"]


@pytest.mark.parametrize("delete", [False, True])
@pytest.mark.parametrize("request_first", [True, False])
def test_typed_ids_do_not_share_edits_or_deletion(paths, tmp_path, delete, request_first):
    path = tmp_path / "codes.json"
    message = (question(SHORT, "", "q"), answer("", B))
    request = (question("如何比较土壤？", "q", "z"), answer("q"))
    first, other = (request, message) if request_first else (message, request)
    export(path, *first)
    with offline(paths) as user:
        src = grant(user, "orca_export", path)
        assert sync(user, src)["added"] == 1
        (item,) = entries(user).values()
        decide(user, item, delete)
    with offline(paths) as user:
        export(path, *other, mtime=102)
        assert sync(user, src)["added"] == 1
        saved = entries(user)
        (independent,) = [r for key, r in saved.items() if key != item["id"]]
        assert independent["body"] == other[1]["text"] and not independent["corrected"]
        for n, rows in enumerate((first + other, other + first), 103):
            export(path, *rows, mtime=n)
            stats = sync(user, src)
            assert stats["removed"] == int(delete)
            assert entries(user) == saved


def seed_flat(user, path, kind, *, turn="q", missing="unlinked", body="", title=SHORT):
    """Use the compatibility caller to write the original untyped fingerprint."""
    src = grant(user, kind, path)
    namespace = digest(kind, path.name)
    messages = conversations.extract_messages(
        [question()], namespace, kind.split("_")[0], BASE, pytest.fail
    )
    old = Research(
        messages[0].thread, turn, title, body, missing, BASE, answer_at=BASE + 4 if body else 0
    )
    with writing(user.client.app.state.db) as db:
        source = db.get(Source, src["id"])
        assert library.put_research(db, OWNER, source, old) == "added"
        assert db.scalar(select(Origin.fingerprint)) == digest(
            "question", source.identity, old.thread, turn
        )
    (item,) = entries(user).values()
    return src, item


@pytest.mark.parametrize("kind", ["orca_export", "grok_export"])
@pytest.mark.parametrize("delete", [False, True])
def test_legacy_collision_is_local_and_persistent(paths, tmp_path, kind, delete):
    path = tmp_path / "legacy.json"
    export(path, question())
    with offline(paths) as user:
        src, old = seed_flat(user, path, kind)
        decide(user, old, delete)
        snapshot = entries(user)
        with writing(user.client.app.state.db) as db:
            marks = set(db.scalars(select(Suppression.fingerprint)))
            keys = set(db.scalars(select(Origin.fingerprint)))
    for n, turn in enumerate(("r", "q", "r"), 101):
        with offline(paths) as user:
            doubtful = question() if turn == "r" else question(SHORT, "q", "z")
            export(path, doubtful, answer(turn), question(SHORT, "ok", "k"), answer("ok", B), mtime=n)
            stats = sync(user, src, "partial")
            assert "unknown_pair" in stats["issues"]
            assert stats["added" if n == 101 else "duplicates"] == 1
            assert sync(user, src, "partial")["checked"] == 0
            rows = entries(user)
            (clean,) = [key for key in rows if key != old["id"]]
            assert rows.pop(clean)["body"] == B and rows == snapshot
            with writing(user.client.app.state.db) as db:
                assert set(db.scalars(select(Suppression.fingerprint))) == marks
                assert (
                    set(db.scalars(select(Origin.fingerprint).where(Origin.entry_id != clean))) == keys
                )


def evidence(user, key):
    """Check persisted originals and decisions, including fields absent from the API."""
    with writing(user.client.app.state.db) as db:

        def values(model, where):
            return [
                tuple(row)
                for row in db.execute(select(*model.__table__.columns).where(where).order_by(model.id))
            ]

        return (
            values(Origin, Origin.entry_id == key),
            values(Entry, Entry.id == key),
            values(Edition, Edition.entry_id == key),
            values(ProjectLink, ProjectLink.entry_id == key),
            values(Suppression, Suppression.owner_id == OWNER),
        )


def clock(user, key):
    with writing(user.client.app.state.db) as db:
        return tuple(
            db.execute(
                select(Origin.fingerprint, Origin.locator, Origin.observed_at).where(
                    Origin.entry_id == key
                )
            ).one()
        )


def turn(explicit, body="", when=4, *, at=BASE):
    request = "q" if explicit else ""
    rows = [dict(question(SHORT, request, "z" if explicit else "q"), timestamp=at)]
    if body:
        rows.append(dict(answer(request, body), timestamp=BASE + when if when else None))
    return rows


def flat_export(user, path, kind, rows):
    """Single prompt with old parser semantics, written via the untyped compatibility caller."""
    export(path, *rows)
    src = grant(user, kind, path)
    engine = kind.split("_")[0]
    messages = conversations.extract_messages(rows, digest(kind, path.name), engine, BASE, pytest.fail)
    (record,) = pair(messages, engine)[0]
    assert record.turn == "q"
    with writing(user.client.app.state.db) as db:
        source = db.get(Source, src["id"])
        flat = replace(record, explicit_request=None, ambiguous_refs=())
        assert library.put_research(db, OWNER, source, flat) == "added"
        assert db.scalar(select(Origin.fingerprint)) == digest(
            "question", source.identity, record.thread, record.turn
        )
    (item,) = entries(user).values()
    return src, item


@pytest.mark.parametrize(
    "answered,kind,typed",
    [
        (True, "orca_export", False),
        (False, "grok_export", False),
        (False, "orca_export", True),
    ],
)
def test_proven_old_turn_keeps_the_same_entry_and_can_receive_an_answer(
    paths, tmp_path, answered, kind, typed
):
    path = tmp_path / "ordinary.json"
    export(path, question(SHORT), answer())
    with offline(paths) as user:
        if typed:
            export(path, question(SHORT))
            src = grant(user, kind, path)
            assert sync(user, src)["added"] == 1
            (item,) = entries(user).values()
            export(path, question(SHORT), answer(), mtime=101)
        else:
            src, item = seed_flat(
                user,
                path,
                kind,
                turn="r",
                missing="" if answered else "no_answer",
                body=A if answered else "",
            )
        decide(user, item, False)
        initial = evidence(user, item["id"])
        identity = clock(user, item["id"])[:2]
    with offline(paths) as user:
        assert sync(user, src)["duplicates" if answered else "updated"] == 1
        (kept,) = entries(user).values()
        assert kept["id"] == item["id"] and kept["body"] == "个人核正。"
        assert len(kept["versions"]) == (2 if answered else 3)
        assert clock(user, item["id"]) == (*identity, BASE + 4)
        saved = evidence(user, item["id"])
        if answered:
            assert saved == initial
        export(path, question(SHORT), answer(), mtime=102)
        assert sync(user, src)["duplicates"] == 1
        assert entries(user) == {item["id"]: kept}
        assert evidence(user, item["id"]) == saved


def personal(user, item, action):
    url = "library/" + item["id"]
    if action == "both":
        decide(user, item, False)
    if action == "edit":
        call(user, url, "PATCH", **consent(item), body="个人核正。")
    if action == "favorite":
        call(user, url, "PATCH", **consent(item), favorite=True)
    if action == "link":
        call(
            user, url + "/project", "PUT", **consent(item), project_id=project(user)["id"], linked=True
        )
    if action == "group":
        other = upload(user, "notes.txt", "虚构土壤对照样本。")["entry"]
        call(
            user,
            url + "/group",
            "PUT",
            **consent(item),
            other_id=other["id"],
            other_version=other["version"],
        )


@pytest.mark.parametrize("explicit", [False, True])
@pytest.mark.parametrize("action", ["edit", "favorite", "both", "link", "group"])
@pytest.mark.parametrize("before", ["", A], ids=["no_answer", "answered"])
def test_unprovable_old_orca_cannot_transfer_personal_decisions(
    paths, tmp_path, explicit, action, before
):
    path = tmp_path / "paired.json"
    with offline(paths) as user:
        src, item = flat_export(user, path, "orca_export", turn(explicit, before))
        personal(user, item, action)
        saved = evidence(user, item["id"])
        original = entries(user)
    for i, direction in enumerate((not explicit, explicit, not explicit), 101):
        with offline(paths) as user:
            export(path, *turn(direction, B, 8), mtime=i)
            stats = sync(user, src, "partial")
            assert "unknown_pair" in stats["issues"] and stats["ignored"] == 1
            assert not stats["added"] and not stats["updated"]
            assert entries(user) == original and evidence(user, item["id"]) == saved
            assert sync(user, src, "partial")["checked"] == 0


@pytest.mark.parametrize("kind", ["orca_export", "grok_export"])
@pytest.mark.parametrize("explicit", [False, True])
@pytest.mark.parametrize("before", [A, ""], ids=["answered", "no_answer"])
def test_flat_short_versions_keep_their_own_clock_and_archive(paths, tmp_path, kind, explicit, before):
    path = tmp_path / "ordinary.json"
    with offline(paths) as user:
        src, item = flat_export(user, path, kind, turn(explicit, before))
        key = item["id"]
        old = clock(user, key)
        initial = evidence(user, key)
    for n, (text, when, expected) in enumerate(
        ((B, 5, "updated"), (B, 7, "duplicates"), (A, 6, "ignored")), 101
    ):
        with offline(paths) as user:
            export(path, *turn(explicit, text, when), mtime=n)
            if kind == "grok_export" and not explicit:
                assert "unknown_pair" in sync(user, src, "partial")["issues"]
                assert evidence(user, key) == initial
                continue
            assert sync(user, src)[expected] == 1
            (kept,) = entries(user).values()
            assert kept["id"] == key and kept["body"] == B and len(kept["versions"]) == 2
            assert clock(user, key) == (*old[:2], BASE + (5 if n == 101 else 7))
            assert {
                call(user, "library/" + key + "/versions/" + v["id"])["body"] for v in kept["versions"]
            } == {before, B}


@pytest.mark.parametrize("explicit", [False, True])
@pytest.mark.parametrize("kind", ["orca_export", "grok_export"])
def test_same_text_or_an_ignored_answer_never_rekeys_old_origin(paths, tmp_path, kind, explicit):
    path = tmp_path / "replay.json"
    with offline(paths) as user:
        src, item = flat_export(user, path, kind, turn(explicit, A))
        decide(user, item, False)
        saved = evidence(user, item["id"])
    for n, (direction, text, when) in enumerate(
        [
            (not explicit, A, 4),
            (explicit, A, 4),
            (not explicit, B, 2),
            (not explicit, A, 8),
            (explicit, B, 6),
        ],
        101,
    ):
        with offline(paths) as user:
            export(path, *turn(direction, text, when), mtime=n)
            if when == 4 and (kind == "orca_export" or (direction and explicit)):
                assert sync(user, src)["duplicates"] == 1
            else:
                assert "unknown_pair" in sync(user, src, "partial")["issues"]
            assert len(entries(user)) == 1 and evidence(user, item["id"]) == saved


@pytest.mark.parametrize("at,when", [(BASE + 1, 8), (None, 8), (BASE, 0), (BASE, 4)])
def test_untyped_version_requires_real_question_time_and_order(paths, tmp_path, at, when):
    path = tmp_path / "evidence.json"
    with offline(paths) as user:
        src, item = flat_export(user, path, "orca_export", turn(True, A))
        saved = evidence(user, item["id"])
        # File time deliberately equals the old question time. Never treat it as evidence.
        export(
            path,
            *turn(True, B, when, at=at),
            question("植物如何生长？", "other", "x"),
            answer("other", B),
            mtime=0,
        )
        stats = sync(user, src, "partial")
        assert "unknown_pair" in stats["issues"] and stats["added"] == 1
        assert len(entries(user)) == 2 and evidence(user, item["id"]) == saved


@pytest.mark.parametrize("action", ["none", "both", "delete"])
@pytest.mark.parametrize("explicit", [False, True])
def test_flat_turn_cannot_be_claimed_via_message_alias(paths, tmp_path, action, explicit):
    path = tmp_path / "switch.json"
    with offline(paths) as user:
        src, item = flat_export(user, path, "orca_export", turn(explicit, A))
        key = item["id"]
        if action != "none":
            decide(user, item, action == "delete")
        saved = evidence(user, key)
    # q is first a possible message alias of r, then the turn itself, then an alias again.
    other = [question(SHORT, "r", "q"), answer("r", A)]
    for i, rows in enumerate((other, turn(not explicit, A), other), 101):
        with offline(paths) as user:
            export(path, *rows, mtime=i)
            if i == 102 and action != "delete":
                assert sync(user, src)["duplicates"] == 1
            else:
                assert "unknown_pair" in sync(user, src, "partial")["issues"]
            assert set(entries(user)) == (set() if action == "delete" else {key})
            assert evidence(user, key) == saved


@pytest.mark.parametrize("explicit", [False, True])
def test_unanswered_personal_turn_cannot_change_key_on_blank_replay(paths, tmp_path, explicit):
    path = tmp_path / "unanswered.json"
    with offline(paths) as user:
        src, item = flat_export(user, path, "orca_export", turn(explicit))
        decide(user, item, False)
        original = evidence(user, item["id"])
    for n, rows in enumerate((turn(not explicit), turn(explicit, A), turn(not explicit)), 101):
        with offline(paths) as user:
            export(path, *rows, mtime=n)
            stats = sync(user, src, "partial")
            assert "unknown_pair" in stats["issues"] and stats["ignored"] == 1
            assert set(entries(user)) == {item["id"]}
            assert evidence(user, item["id"]) == original


@pytest.mark.parametrize("delete", [False, True])
def test_message_candidate_never_claims_a_raw_key_even_with_matching_text(paths, tmp_path, delete):
    path = tmp_path / "same.json"
    export(path, question(SHORT), answer())
    with offline(paths) as user:
        src, old = seed_flat(user, path, "orca_export", body=A, missing="")
        decide(user, old, delete)
        before = entries(user)
    with offline(paths) as user:
        stats = sync(user, src, "partial")
        assert stats["issues"] == ["unknown_pair"] and not stats["added"]
        assert entries(user) == before
        export(path, question(SHORT, "r", "different"), answer(), mtime=101)
        assert sync(user, src)["added"] == 1
        assert len(entries(user)) == len(before) + 1


def test_legacy_collision_is_scoped_to_the_owner_source_and_thread(user):
    old = Research("one", "q", SHORT, "", "unlinked", BASE)
    incoming = replace(
        old,
        turn="r",
        body=A,
        missing="",
        answer_at=BASE + 4,
        explicit_request=True,
        ambiguous_refs=("q",),
    )
    with writing(user.state.db) as db:

        def source(owner, name):
            row = Source(owner_id=owner, kind="orca_export", label="虚构", identity=name)
            db.add(row)
            db.flush()
            return row

        main = source(OWNER, "main")
        other = source(OWNER, "other")
        unrelated = source("second", "main")
        assert library.put_research(db, OWNER, main, old) == "added"
        uncertain = []
        for src, record in (
            (main, replace(incoming, thread="two")),
            (other, incoming),
            (unrelated, incoming),
        ):
            outcome = library.put_research(db, src.owner_id, src, record, on_ambiguous=uncertain.append)
            assert outcome == "added"
        assert not uncertain
        assert (
            library.put_research(db, OWNER, main, incoming, on_ambiguous=uncertain.append) == "ignored"
        )
        assert uncertain == [incoming]


def message_snapshot(text, body="", when=4, *, dated=True):
    prompt = dict(question(text, "", "q"), timestamp=BASE if dated else None)
    if not body:
        return [prompt]
    reply = dict(answer("", body), timestamp=BASE + when if when else None)
    return [prompt, reply]


@pytest.mark.parametrize(
    "left,right", [(SHORT, "如何核对右？"), (FIRST, SECOND)], ids=["short", "folded"]
)
@pytest.mark.parametrize(
    "kind,first,second,dated",
    [
        ("orca_export", "", "", True),
        ("grok_export", "", "", True),
        ("orca_export", "", B, True),
        ("orca_export", A, B, True),
        ("orca_export", A, A, True),
        ("orca_export", A, B, False),
        ("orca_export", A, "", True),
    ],
)
def test_message_collision_across_snapshots_leaves_original_evidence(
    paths, tmp_path, left, right, kind, first, second, dated
):
    path = tmp_path / "message.json"
    original = message_snapshot(left, first, 4 if dated else 0, dated=dated)
    conflicting = message_snapshot(right, second, 4 if dated else 0, dated=dated)
    export(path, *original)
    expected = "partial" if kind == "grok_export" or len(left) > 300 else "done"
    with offline(paths) as user:
        src = grant(user, kind, path)
        assert sync(user, src, expected)["added"] == 1
        (item,) = entries(user).values()
        personal(user, item, "link")
        key = item["id"]
        decide(user, entries(user)[key], False)
        saved = evidence(user, key)
        prior = entries(user)
    for n, rows in enumerate((conflicting, original, conflicting), 101):
        with offline(paths) as user:
            export(path, *rows, mtime=n)
            if rows is conflicting:
                stats = sync(user, src, "partial")
                assert "unknown_pair" in stats["issues"] and stats["ignored"] == 1
                assert not stats["added"] and not stats["updated"]
                assert sync(user, src, "partial")["checked"] == 0
            else:
                assert sync(user, src, expected)["duplicates"] == 1
            assert evidence(user, key) == saved and entries(user) == prior
    with offline(paths) as user:
        decide(user, prior[key], True)
        removed = evidence(user, key)
    with offline(paths) as user:
        export(path, *conflicting, mtime=110)
        assert sync(user, src, expected)["removed"] == 1
        assert not entries(user) and evidence(user, key) == removed


@pytest.mark.parametrize(
    "left,right", [(SHORT, "如何核对右？"), (FIRST, SECOND)], ids=["short", "folded"]
)
def test_message_replay_fill_tie_and_strictly_later_revision(paths, tmp_path, left, right):
    path = tmp_path / "sequence.json"
    export(path, *message_snapshot(left))
    expected = "partial" if len(left) > 300 else "done"
    with offline(paths) as user:
        src = grant(user, "orca_export", path)
        assert sync(user, src, expected)["added"] == 1
        (item,) = entries(user).values()
        key = item["id"]
        identity = clock(user, key)[:2]
    for n, (text, body, when, result, versions, source_time) in enumerate(
        (
            (left, A, 4, "updated", 2, 4),
            (left, A, 6, "duplicates", 2, 6),
            (right, B, 5, "ignored", 2, 6),
            (left, B, 6, "updated", 3, 6),
            (left, A, 6, "ignored", 3, 6),
            (right, B, 9, "updated", 4, 9),
            (right, B, 9, "duplicates", 4, 9),
        ),
        101,
    ):
        with offline(paths) as user:
            export(path, *message_snapshot(text, body, when), mtime=n)
            pending = n in (104, 105)
            conflict = n == 103 or pending
            stats = sync(user, src, "partial" if conflict else expected)
            assert stats[result] == 1 and ("unknown_pair" in stats["issues"]) == conflict
            (current,) = entries(user).values()
            assert current["id"] == key and len(current["versions"]) == versions
            assert current["body"] == ("" if pending else B if when == 9 else A)
            assert (current["missing"] == "ambiguous") == pending
            assert clock(user, key) == (*identity, BASE + source_time)


@pytest.mark.parametrize("kind", ["orca_export", "grok_export"])
def test_message_conflict_does_not_claim_the_request_with_the_same_code(paths, tmp_path, kind):
    path = tmp_path / "roles.json"
    left = message_snapshot(SHORT)
    right = message_snapshot("为什么会形成潮汐？")
    separate = [question("如何测量土壤湿度？", "q", "z"), answer("q", B)]
    export(path, *left)
    with offline(paths) as user:
        src = grant(user, kind, path)
        sync(user, src, "partial" if kind == "grok_export" else "done")
        (item,) = entries(user).values()
        key = item["id"]
        saved = evidence(user, key)
    for n, rows in enumerate((right + separate, separate + right, right + separate), 101):
        with offline(paths) as user:
            export(path, *rows, mtime=n)
            stats = sync(user, src, "partial")
            assert "unknown_pair" in stats["issues"] and stats["ignored"] == 1
            assert stats["added" if n == 101 else "duplicates"] == 1
            found = entries(user)
            (other,) = [v for k, v in found.items() if k != key]
            assert other["body"] == B and not other["corrected"] and not other["favorite"]
            assert evidence(user, key) == saved


@pytest.mark.parametrize("kind", ["orca_export", "grok_export"])
@pytest.mark.parametrize("texts", [(SHORT, "如何核对右？"), (FIRST, SECOND)], ids=["short", "folded"])
@pytest.mark.parametrize("initial", ["first", "second", "both"])
def test_message_group_and_single_unanswered_snapshot_cannot_cycle_versions(
    paths, tmp_path, kind, texts, initial
):
    path = tmp_path / "alternating.json"
    one, two = (message_snapshot(text) for text in texts)
    group = one + two
    start = {"first": one, "second": two, "both": group}[initial]
    partial = kind == "grok_export" or len(texts[0]) > 300
    export(path, *start)
    with offline(paths) as user:
        src = grant(user, kind, path)
        assert sync(user, src, "partial" if partial or start is group else "done")["added"] == 1
        (item,) = entries(user).values()
        key = item["id"]
        decide(user, item, False)
        original = evidence(user, key)
    sequence = (one, group, two, group) if start is group else (group, start, two + one, start)
    for n, rows in enumerate(sequence, 101):
        with offline(paths) as user:
            export(path, *rows, mtime=n)
            if start is group or rows is not start:
                assert "unknown_pair" in sync(user, src, "partial")["issues"]
            else:
                assert sync(user, src, "partial" if partial else "done")["duplicates"] == 1
            assert set(entries(user)) == {key}
            assert evidence(user, key) == original


def request_snapshot(text, body="", when=4):
    rows = [question(text, "r", "q")]
    if body:
        rows.append(dict(answer("r", body), timestamp=BASE + when if when else None))
    return rows


@pytest.mark.parametrize("kind", ["orca_export", "grok_export"])
@pytest.mark.parametrize(
    "first,second,when",
    [(A, A, 4), (A, B, 4), ("", "", 0), ("", B, 8), (A, B, 0), (A, B, 2), (A, "", 0)],
    ids=["same_answer", "other_answer", "blank", "other_fill", "undated", "stale", "no_new_answer"],
)
def test_changed_request_prompt_cannot_take_personal_evidence(
    paths, tmp_path, kind, first, second, when
):
    path = tmp_path / "requests.json"
    left = request_snapshot("如何核对左？", first)
    right = request_snapshot("如何核对右？", second, when)
    export(path, *left)
    with offline(paths) as user:
        src = grant(user, kind, path)
        assert sync(user, src)["added"] == 1
        (item,) = entries(user).values()
        key = item["id"]
        personal(user, item, "link")
        decide(user, entries(user)[key], False)
        saved = evidence(user, key)
        prior = entries(user)
    for n, rows in enumerate((right, left, right), 101):
        with offline(paths) as user:
            export(path, *rows, mtime=n)
            if rows is right:
                stats = sync(user, src, "partial")
                assert stats["ignored"] == 1 and "unknown_pair" in stats["issues"]
                assert not stats["added"] and not stats["updated"]
            else:
                assert sync(user, src)["duplicates"] == 1
            assert entries(user) == prior and evidence(user, key) == saved


@pytest.mark.parametrize("kind", ["orca_export", "grok_export"])
def test_explicit_request_keeps_valid_fills_corrections_and_order(paths, tmp_path, kind):
    path = tmp_path / "corrections.json"
    left, right = "如何核对左？", "如何核对右？"
    export(path, *request_snapshot(left))
    with offline(paths) as user:
        src = grant(user, kind, path)
        sync(user, src)
        (item,) = entries(user).values()
        key = item["id"]
        decide(user, item, False)
        identity = clock(user, key)[:2]
    for n, (text, body, when, action, versions) in enumerate(
        (
            (left, A, 0, "updated", 3),
            (left, B, 0, "updated", 4),
            (left, B, 4, "duplicates", 4),
            (left, A, 4, "updated", 5),
            (left, B, 4, "ignored", 5),
            (right, A, 8, "updated", 6),
            (right, A, 8, "duplicates", 6),
        ),
        101,
    ):
        with offline(paths) as user:
            export(path, *request_snapshot(text, body, when), mtime=n)
            pending = n in (104, 105)
            stats = sync(user, src, "partial" if pending else "done")
            assert stats[action] == 1 and ("unknown_pair" in stats["issues"]) == pending
            (cur,) = entries(user).values()
            assert cur["id"] == key and len(cur["versions"]) == versions
            assert cur["title"] == text and cur["body"] == "个人核正。" and cur["favorite"]
            # The effective card has a personal answer even when the original
            # source is pending. Check both views independently.
            assert not cur["missing"]
            with writing(user.client.app.state.db) as db:
                raw = db.get(Entry, key)
                assert raw.missing == ("ambiguous" if pending else "")
                assert raw.body == ("" if pending else body)
            assert clock(user, key) == (*identity, BASE + when if when else 0)


@pytest.mark.parametrize("kind", ["orca_export", "grok_export"])
@pytest.mark.parametrize("typed", ["request", "message", "flat"])
def test_only_explicit_pending_group_can_resolve_a_different_representative(
    paths, tmp_path, kind, typed
):
    path = tmp_path / "pending.json"
    prompts = ("如何核对左？", "如何核对右？")
    rows = [question(text, "" if typed == "message" else "r", "q") for text in prompts]
    export(path, *rows)
    with offline(paths) as user:
        if typed == "flat":
            src, initial = seed_flat(user, path, kind, turn="r", missing="ambiguous", title=prompts[0])
        else:
            src = grant(user, kind, path)
            assert "unknown_pair" in sync(user, src, "partial")["issues"]
            (initial,) = entries(user).values()
        assert initial["missing"] == "ambiguous" and initial["title"] in prompts
        key = initial["id"]
        assert clock(user, key)[2] == 0
        other = next(text for text in prompts if text != initial["title"])
        decide(user, initial, False)
        saved = evidence(user, key)
    with offline(paths) as user:
        make_rows = message_snapshot if typed == "message" else request_snapshot
        export(path, *make_rows(other, A, 7), mtime=101)
        if typed != "request":
            assert "unknown_pair" in sync(user, src, "partial")["issues"]
            assert set(entries(user)) == {key} and evidence(user, key) == saved
            return
        assert sync(user, src)["updated"] == 1
        (kept,) = entries(user).values()
        assert kept["id"] == key and kept["title"] == other
        assert kept["body"] == "个人核正。" and kept["favorite"]
        assert len(kept["versions"]) == 3 and clock(user, key)[2] == BASE + 7
        assert call(user, "library/" + key + "/versions/" + kept["versions"][0]["id"])["body"] == A
        export(path, *make_rows(other, A, 7), mtime=102)
        assert sync(user, src)["duplicates"] == 1
        assert entries(user) == {key: kept}


@pytest.mark.parametrize(
    "kind,snapshot",
    [
        ("orca_export", message_snapshot),
        ("orca_export", request_snapshot),
        ("grok_export", request_snapshot),
    ],
)
def test_only_a_known_earlier_import_is_a_clean_stale_replay(paths, tmp_path, kind, snapshot):
    path = tmp_path / "earlier.json"
    left, right, edited = "如何核对左？", "如何核对右？", "如何核对中间？"
    export(path, *snapshot(left, A, 2))
    with offline(paths) as user:
        src = grant(user, kind, path)
        assert sync(user, src)["added"] == 1
        (item,) = entries(user).values()
        key = item["id"]
        export(path, *snapshot(right, B, 4), mtime=101)
        assert sync(user, src)["updated"] == 1
        call(
            user,
            "library/" + key,
            "PATCH",
            **consent(entries(user)[key]),
            title=edited,
            body=A,
            favorite=True,
        )
        export(path, *snapshot(right, B, 8), mtime=102)
        assert sync(user, src)["duplicates"] == 1
        assert clock(user, key)[2] == BASE + 8
        saved = evidence(user, key)
        prior = entries(user)
        assert len(prior[key]["versions"]) == 3
    for n, (text, body, when, known) in enumerate(
        (
            (left, A, 6, True),
            (left, B, 6, False),
            (edited, A, 6, False),
            (left, A, 8, False),
            (left, A, 0, False),
            (left, A, 6, True),
        ),
        103,
    ):
        with offline(paths) as user:
            rows = snapshot(text, body, when)
            rows[0]["project_hint"] = "模拟旧稿"
            export(path, *rows, mtime=n)
            stats = sync(user, src, "done" if known else "partial")
            assert stats["ignored"] == 1 and ("unknown_pair" in stats["issues"]) != known
            assert not stats["updated"] and not stats["added"]
            assert not call(user, "projects")["projects"]
            assert evidence(user, key) == saved and entries(user) == prior


def parsed_message(rows, namespace="fixture", engine="orca"):
    messages = conversations.extract_messages(rows, namespace, engine, BASE, pytest.fail)
    (record,) = pair(messages, engine)[0]
    return record


def test_multiple_message_prompts_requires_two_distinct_eligible_questions():
    left, right = question(FIRST, ""), question(SECOND, "")
    same = dict(left, timestamp=BASE - 1)
    mixed = parsed_message([left, right, same])
    assert mixed.multiple_message_prompts and mixed.missing == "ambiguous"
    assert "multiple_message_prompts" not in repr(mixed)
    assert mixed == parsed_message([same, right, left])
    assert not Research("one", "q", SHORT, "", "ambiguous", BASE).multiple_message_prompts
    for rows in (
        [left, same],
        [left, question("举个例子", "")],
        [left, answer(""), dict(answer("", B), id="b", timestamp=BASE + 7)],
        [question(FIRST), question(SECOND)],
    ):
        assert not parsed_message(rows).multiple_message_prompts


@pytest.mark.parametrize("kind", ["orca_export", "grok_export"])
@pytest.mark.parametrize("prompts", [(SHORT, "如何核对右？"), (FIRST, SECOND)], ids=["short", "folded"])
@pytest.mark.parametrize("edited", [False, True])
def test_message_group_cannot_be_resolved_by_its_representative(paths, tmp_path, kind, prompts, edited):
    path = tmp_path / "representative.json"
    left, right = [question(text, "") for text in prompts]
    group = [right, left, right]
    pending = parsed_message(group, digest(kind, path.name), kind.split("_")[0])
    candidates = {parsed_message([row]).long_prompt_digest or row["text"]: row for row in (left, right)}
    representative = candidates[pending.long_prompt_digest or pending.title]
    export(path, *group)
    with offline(paths) as user:
        src = grant(user, kind, path)
        stats = sync(user, src, "partial")
        assert stats["added"] == 1 and "unknown_pair" in stats["issues"]
        (initial,) = entries(user).values()
        assert initial["missing"] == "ambiguous" and not initial["body"]
        key = initial["id"]
        original = call(user, "library/" + key + "/versions/" + initial["versions"][0]["id"])
        assert "multiple_message_prompts" not in str((initial, original, stats))
        with writing(user.client.app.state.db) as db:
            origin = db.scalar(select(Origin).where(Origin.entry_id == key))
            source = db.get(Source, src["id"])
            assert origin.fingerprint == digest(
                "question-message-v2", source.identity, pending.thread, "q"
            )
            assert origin.digest not in str((initial, original, stats))
        if edited:
            personal(user, initial, "link")
            decide(user, entries(user)[key], False)
        saved = evidence(user, key)
        prior = entries(user)
        assert clock(user, key)[2] == 0
    for n, rows in enumerate(
        (
            [representative, answer("")],
            [left, right],
            [representative, dict(answer("", B), timestamp=BASE + 9)],
            [representative, dict(answer(""), timestamp=None)],
        ),
        101,
    ):
        with offline(paths) as user:
            export(path, *rows, mtime=n)
            stats = sync(user, src, "partial")
            assert "unknown_pair" in stats["issues"]
            assert stats["duplicates" if n == 102 else "ignored"] == 1
            assert not stats["added"] and not stats["updated"]
            assert entries(user) == prior and evidence(user, key) == saved
            assert sync(user, src, "partial")["checked"] == 0
    with offline(paths) as user:
        decide(user, prior[key], True)
        removed = evidence(user, key)
        export(path, *group, mtime=106)
        assert sync(user, src, "partial")["removed"] == 1
        assert not entries(user) and evidence(user, key) == removed


@pytest.mark.parametrize("reobserve", [False, True])
def test_old_pending_message_needs_positive_multi_prompt_evidence(paths, tmp_path, reobserve):
    path = tmp_path / "original.json"
    group = [question("如何核对左？", ""), question("如何核对右？", "")]
    text = parsed_message(group).title
    single = message_snapshot(text, A)
    # An older reader saw just one prompt and two answers at different times.
    export(path, *single, dict(answer("", B), id="b", timestamp=BASE + 7))
    with offline(paths) as user:
        src = grant(user, "orca_export", path)
        assert sync(user, src, "partial")["added"] == 1
        (initial,) = entries(user).values()
        assert initial["missing"] == "ambiguous"
        key = initial["id"]
        original = clock(user, key)
        assert original[2] == 0
        if reobserve:
            before = evidence(user, key)
            export(path, *group, mtime=101)
            assert "unknown_pair" in sync(user, src, "partial")["issues"]
            assert entries(user) == {key: initial} and clock(user, key) == original
            assert evidence(user, key)[1:] == before[1:]
        saved = evidence(user, key)
    with offline(paths) as user:
        export(path, *single, mtime=102)
        if reobserve:
            stats = sync(user, src, "partial")
            assert stats["ignored"] == 1 and "unknown_pair" in stats["issues"]
            assert evidence(user, key) == saved
        else:
            assert sync(user, src)["updated"] == 1
            (resolved,) = entries(user).values()
            assert resolved["id"] == key and resolved["body"] == A
            assert len(resolved["versions"]) == 2 and not resolved["missing"]
