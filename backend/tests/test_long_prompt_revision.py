"""Abbreviated titles must not hide changes to a filtered research question."""

import pytest
from library_support import call, consent, grant, sync, user_message
from test_research_replay import BASE, A, answer, export, offline

from app.services.research import digest


def prompt(size, middle):
    start = "如何比较陶土的耐热性，"
    side = (size - len(start) - len(middle) - 1) // 2
    prefix = start + "甲" * side + middle
    return prefix + "乙" * (size - len(prefix) - 1) + "？"


def write(path, text, when, serial):
    question = user_message(text, id="q", session_id="fiction", timestamp=BASE + 1)
    export(path, question, answer(when, A, f"a{serial}"), mtime=100 + serial)


def current(user):
    (item,) = call(user, "library")["items"]
    return call(user, "library/" + item["id"])


@pytest.mark.parametrize("kind", ["orca_export", "grok_export"])
@pytest.mark.parametrize("length", [300, 600, 12000])
@pytest.mark.parametrize("change", [False, True], ids=["replay", "revision"])
def test_same_turn_same_answer(paths, tmp_path, kind, length, change):
    path = tmp_path / "ceramics.json"
    before = prompt(length, "山地试片")
    after = prompt(length, "河谷试片") if change else before
    state = "partial" if length > 300 else "done"
    issues = ["incomplete"] if length > 300 else []
    write(path, before, 2, 1)
    with offline(paths) as user:
        src = grant(user, kind, path)
        assert sync(user, src, state)["issues"] == issues
        initial = current(user)
        write(path, after, 4, 2)
        stats = sync(user, src, state)
        assert stats["issues"] == issues
        assert stats["updated"] == int(change) and stats["duplicates"] == int(not change)
        item = current(user)
        assert item["id"] == initial["id"] and item["body"] == A
        assert len(item["versions"]) == 1 + int(change)
        assert len(item["title"]) == 300
        assert (initial["title"] == item["title"]) == (length > 300 or not change)
        if length > 300:
            route = "library/" + item["id"] + "/versions/"
            history = [call(user, route + v["id"]) for v in item["versions"]]
            assert all(v["title"] == item["title"] and v["body"] == A for v in history)
            assert "试片" not in str((item, history))
    with offline(paths) as user:
        assert current(user) == item
        write(path, after, 8, 3)
        replay = sync(user, src, state)
        assert replay["issues"] == issues and replay["duplicates"] == 1
        unchanged = current(user)
        assert unchanged["versions"] == item["versions"]
        assert unchanged["sources"][0]["observed_at"] == BASE + 8
        write(path, before, 6, 4)
        assert sync(user, src, state)["ignored" if change else "duplicates"] == 1
        assert current(user) == unchanged


@pytest.mark.parametrize("kind", ["orca_export", "grok_export"])
def test_same_clock_middle_conflict_stays_unresolved_until_new_evidence(paths, tmp_path, kind):
    path = tmp_path / "equal.json"
    a, b = prompt(600, "山地试片"), prompt(600, "河谷试片")
    write(path, a, 4, 1)
    with offline(paths) as user:
        src = grant(user, kind, path)
        sync(user, src, "partial")
        initial = current(user)
        pick = {"source": "research", "id": initial["id"], "version": initial["version"]}
        preview = call(user, "organizer/preview", "POST", items=[pick])
        assert preview["materials"][0]["text"] == A
        for result in (initial, preview):
            assert "试片" not in str(result) and "long_prompt_digest" not in str(result)
            assert digest("filtered-long-prompt-v1", a) not in str(result)
        write(path, b, 4, 2)
        assert "unknown_pair" in sync(user, src, "partial")["issues"]
        held = current(user)
        assert held["missing"] == "ambiguous" and not held["body"] and len(held["versions"]) == 2
        assert not call(user, "organizer/" + preview["id"])["materials"]
    with offline(paths) as user:
        for i, text in enumerate((a, b, a, b), 3):
            write(path, text, 4, i)
            assert "unknown_pair" in sync(user, src, "partial")["issues"]
            assert current(user) == held
        write(path, b, 9, 7)
        assert sync(user, src, "partial")["issues"] == ["incomplete"]
        resolved = current(user)
        assert resolved["body"] == A and not resolved["missing"]
        assert resolved["id"] == held["id"] and len(resolved["versions"]) == 3
        call(user, "library/" + resolved["id"], "DELETE", **consent(resolved))
        write(path, a, 10, 8)
        assert sync(user, src, "partial")["removed"] == 1
        assert not call(user, "library")["total"]
