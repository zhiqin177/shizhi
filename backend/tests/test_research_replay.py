"""FR2/FR3 regression with fictional exports, real import, SQLite and in-process HTTP."""

import os
from contextlib import contextmanager
from itertools import permutations
from types import SimpleNamespace

import pytest
from conftest import FakeAccounts, open_client, sign_in
from library_support import (
    answer_message,
    call,
    consent,
    grant,
    launch,
    sync,
    user_message,
    wait,
    write_export,
)
from test_app_discovery import allow, choice, connect, sandbox, signed

from app.main import create_app
from app.services.research import pair
from app.tools import conversations, transcripts

BASE = 1_740_000_000_000
Q = "哪种虚构陶土更耐热？"
A = "样本甲砂耐热性一般。"
B = "样本乙泥耐热性更好。"
C = "样本丙石尚需复验。"
BODIES = {2: A, 4: B, 6: C, 8: B}


def question(when=1, turn="T1"):
    return user_message(Q, turn, id="q", session_id="fiction", timestamp=BASE + when if when else None)


def answer(when, body=None, ref="a", turn="T1", **kw):
    return answer_message(
        body or BODIES[when],
        turn,
        id=ref,
        session_id="fiction",
        timestamp=BASE + when if when else None,
        **kw,
    )


def export(path, *rows, mtime=100):
    write_export(path, rows)
    tick = (BASE + mtime) * 1_000_000
    os.utime(path, ns=(tick, tick))


@contextmanager
def offline(paths):
    def forbidden(*args, **kwargs):
        pytest.fail("No provider calls in an export test")

    accounts = FakeAccounts()
    with open_client(create_app(paths, accounts=accounts, generate=forbidden)) as client:
        sign_in(client)
        yield SimpleNamespace(client=client)
        assert not accounts.calls


def current(user):
    page = call(user, "library", q="陶土")
    assert page["total"] == 1
    return call(user, "library/" + page["items"][0]["id"])


def test_replayed_identical_revision_advances_only_source_clock(user, tmp_path):
    path = tmp_path / "sample.json"
    export(path, question(), answer(2))
    source = grant(user, "orca_export", path)
    trace = []
    for i, t in enumerate((2, 4, 8, 6, 8, 4)):
        export(path, question(), answer(t), mtime=100 + i)
        stats = sync(user, source)
        entry = current(user)
        (code,) = [k for k in ("added", "updated", "duplicates", "ignored") if stats[k]]
        trace.append(
            (
                t,
                code,
                entry["sources"][0]["observed_at"] - BASE,
                entry["version"],
                len(entry["versions"]),
                entry["body"],
            )
        )
        if i == 1:
            before = entry
        if i == 2:
            duplicate = entry
        if i == 3:
            hits = [call(user, "library", q=w)["total"] for w in ("乙泥", "丙石")]
    print("clock trace", trace, "search after t6", hits)
    assert hits == [1, 0]
    assert trace == [
        (2, "added", 2, 1, 1, A),
        (4, "updated", 4, 2, 2, B),
        (8, "duplicates", 8, 2, 2, B),
        (6, "ignored", 8, 2, 2, B),
        (8, "duplicates", 8, 2, 2, B),
        (4, "duplicates", 8, 2, 2, B),
    ]
    assert duplicate["updated_at"] == before["updated_at"]
    assert duplicate["versions"] == before["versions"]


@pytest.mark.parametrize("order", list(permutations((2, 4, 6, 8))), ids=lambda p: "".join(map(str, p)))
def test_all_arrival_orders_survive_restart(paths, tmp_path, order):
    path = tmp_path / "sample.json"
    export(path, question(), answer(order[0]))
    with offline(paths) as user:
        source = grant(user, "orca_export", path)
        for i, t in enumerate(order):
            export(path, question(), answer(t), mtime=100 + i)
            sync(user, source)
        first = current(user)
        hits = [call(user, "library", q=w)["total"] for w in ("乙泥", "丙石")]
    with offline(paths) as user:
        reopened = current(user)
        assert reopened["body"] == first["body"] == B, order
        assert first["sources"][0]["observed_at"] == reopened["sources"][0]["observed_at"] == BASE + 8
        assert hits == [1, 0]
        assert call(user, "library", q="乙泥")["total"] == 1
        assert call(user, "library", q="丙石")["total"] == 0


@pytest.mark.parametrize("order,same_id", [((8, 4), False), ((4, 8), True)])
def test_same_text_in_one_export_then_older_answer(user, tmp_path, order, same_id):
    path = tmp_path / "sample.json"
    export(path, question(), answer(order[0]), answer(order[1], ref="a" if same_id else "b"))
    source = grant(user, "orca_export", path)
    assert sync(user, source)["added"] == 1
    initial = current(user)
    export(path, question(), answer(6), mtime=101)
    result = sync(user, source)
    final = current(user)
    print("same_id", same_id, order, initial["sources"][0]["observed_at"] - BASE, final["body"])
    assert final["body"] == B and result["ignored"] == 1
    assert initial["sources"][0]["observed_at"] == BASE + 8
    assert len(final["versions"]) == 1


@pytest.fixture
def export_client(paths):
    with signed(sandbox(paths, lambda _: ({"kimi": "Kimi"}, False))) as user:
        yield user


@pytest.mark.parametrize("kind", ["orca_export", "grok_export", "ai_file"])
def test_missing_clock_does_not_block_late_answer_or_override_a_dated_one(
    export_client, tmp_path, kind
):
    user = export_client
    path = tmp_path / "research.json"
    export(path, question(None))
    if kind == "ai_file":
        allow(user)
        source = connect(user, choice(path), automatic=False)["sources"][0]
        initial_stats = wait(user, source["recent"])["stats"]
    else:
        source = grant(user, kind, path)
        initial_stats = sync(user, source)
    assert initial_stats["missing"] == 1
    initial = current(user)
    assert initial["missing"] == "no_answer" and not initial["body"]
    assert call(user, "library", missing=True)["total"] == 1
    export(path, question(None), answer(4), mtime=101)
    assert sync(user, source)["updated"] == 1
    filled = current(user)
    assert filled["id"] == initial["id"] and filled["body"] == B
    assert call(user, "library", missing=True)["total"] == 0
    assert {v["reason"] for v in filled["versions"]} == {"import", "answer"}
    export(path, question(None), answer(None, B), mtime=102)
    assert sync(user, source)["duplicates"] == 1
    assert current(user) == filled
    export(path, question(None), answer(None, A), mtime=103)
    assert sync(user, source)["ignored"] == 1
    assert current(user) == filled
    export(path, question(None), answer(6), mtime=104)
    assert sync(user, source)["updated"] == 1
    assert current(user)["body"] == C


def test_undated_first_answer_and_replay_cannot_block_explicit_revision(user, tmp_path):
    path = tmp_path / "sample.json"
    export(path, question(), answer(None, A))
    source = grant(user, "orca_export", path)
    assert sync(user, source)["added"] == 1
    for i in (200, 300):
        export(path, question(), answer(None, A), mtime=i)
        assert sync(user, source)["duplicates"] == 1
        assert len(current(user)["versions"]) == 1
    export(path, question(), answer(4), mtime=400)
    assert sync(user, source)["updated"] == 1
    assert current(user)["body"] == B


@pytest.mark.parametrize("reader", ["export", "generic"])
def test_pairing_uses_only_valid_answers_in_the_right_turn(reader):
    def read(rows):
        if reader == "generic":
            return transcripts.messages(rows, "export", "source", BASE + 100, pytest.fail)
        return conversations.extract_messages(rows, "source", "orca", BASE + 100, pytest.fail)

    rows = [
        question(),
        answer(4),
        answer(None, B),
        answer(8, complete=False),
        question(turn="T2"),
        answer(8, turn="T2"),
        answer(6, turn="T2"),
    ]
    results, filtered, unmatched = pair(read(rows), "orca")
    assert [(r.body, r.answer_at, r.missing) for r in results] == [
        (B, BASE + 4, ""),
        ("", 0, "ambiguous"),
    ]
    assert (filtered, unmatched) == (0, 1)
    for bad in (None, "invalid", False):
        rows = [question(), {**answer(8), "timestamp": bad}]
        assert pair(read(rows), "orca")[0][0].answer_at == 0
    results, _, unmatched = pair(read([question(9), answer(8)]), "orca")
    assert results[0].missing == "unlinked" and not results[0].body and unmatched == 1


def test_ambiguous_answers_cannot_hide_a_valid_revision_or_be_used_as_evidence(user, tmp_path):
    path = tmp_path / "sample.json"
    export(path, question(), answer(4), answer(6))
    source = grant(user, "orca_export", path)
    stats = sync(user, source, "partial")
    assert stats["missing"] == 1 and "unknown_pair" in stats["issues"]
    pending = current(user)
    assert pending["missing"] == "ambiguous" and not pending["body"]
    assert call(user, "library", q="乙泥")["total"] == 0
    export(path, question(), answer(4), mtime=101)
    assert sync(user, source)["updated"] == 1
    confirmed = current(user)
    export(path, question(), answer(6), answer(8), mtime=102)
    assert sync(user, source, "partial")["ignored"] == 1
    assert current(user) == confirmed
    export(path, question(), answer(6), mtime=103)
    assert sync(user, source)["updated"] == 1
    assert current(user)["body"] == C


def test_manual_edit_and_removal_survive_new_source_versions_and_restart(paths, tmp_path):
    path = tmp_path / "sample.json"
    export(path, question(), answer(4))
    with offline(paths) as user:
        source = grant(user, "orca_export", path)
        sync(user, source)
        initial = current(user)
        route = "library/" + initial["id"]
        edited = call(
            user, route, "PATCH", **consent(initial), body="手改紫釉按厚度分组。", tags=["釉料"]
        )
        for i, (t, action) in enumerate([(8, "duplicates"), (6, "ignored"), (10, "updated")]):
            export(path, question(), answer(t, C if t == 10 else None), mtime=110 + i)
            assert sync(user, source)[action] == 1
            row = current(user)
            assert row["body"] == edited["body"] and row["tags"] == ["釉料"]
            assert call(user, "library", q="紫釉")["total"] == 1
            assert call(user, "library", q="丙石")["total"] == 0
        assert len(row["versions"]) == 3
        latest = next(v for v in row["versions"] if v["reason"] == "update")
        url = route + "/versions/" + latest["id"]
        assert call(user, url)["body"] == C
        assert call(user, route, "DELETE", **consent(row))["removed"]
    with offline(paths) as user:
        export(path, question(), answer(12, B), mtime=120)
        assert sync(user, source)["removed"] == 1
        assert call(user, "library")["total"] == 0
        assert call(user, url, status=404)["error"]["code"] == "not_found"


def test_large_export_does_not_mark_unwritten_start_as_complete(user, tmp_path):
    path = tmp_path / "sample.json"
    rows = [
        m
        for i in range(2001)
        for m in (
            user_message(f"哪种陶土更耐热？批次{i:04}", str(i), id=f"q{i}"),
            answer_message(f"虚构样品编号{i:04}可复核。", str(i), id=f"a{i}"),
        )
    ]
    export(path, *rows)
    source = grant(user, "orca_export", path)

    first = wait(user, launch(user, source))
    second = wait(user, launch(user, source))
    hits = [call(user, "library", q=f"样品编号{i:04}")["total"] for i in (0, 1000, 2000)]
    print(
        "large export",
        first["state"],
        first["stats"]["added"],
        second["state"],
        second["stats"]["checked"],
        hits,
    )
    assert hits == [1, 1, 1]
    assert call(user, "library")["total"] == 2001
    assert first["state"] == second["state"] == "done" and second["stats"]["checked"] == 0


def test_acknowledgment_is_not_a_completed_unkeyed_answer():
    rows = [
        question(turn=""),
        answer(2, "我会先查。", turn=""),
        dict(question(3, turn=""), id="q2", text="为什么海水有咸味？"),
        answer(4, ref="late", turn=""),
    ]
    messages = conversations.extract_messages(rows, "source", "orca", BASE + 100, pytest.fail)
    items, _, _ = pair(messages, "orca")
    assert [(r.missing, r.body) for r in items] == [("incomplete", ""), ("unlinked", "")]
