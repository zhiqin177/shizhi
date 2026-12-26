"""A disputed daily must not attach to a random report or block other parts."""

import pytest
from library_support import call, consent, grant, sync, upload
from test_daily_progress import delivery, snapshot, write
from test_grok_daily import NINE

from app.tools import daily, daily_progress


@pytest.mark.parametrize("first", [True, False])
@pytest.mark.parametrize("position", [1, 2])
def test_daily_keeps_an_ambiguous_part_retryable_without_borrowing_edits(t, first, position):
    t.now = NINE
    batches = [delivery(i, total=2) for i in (1, 2)]
    ambiguous = batches[position - 1]["text"]
    for filename in ("独立.md", "临时.md") if first else ("临时.md", "独立.md"):
        body = ambiguous if filename == "独立.md" else "另一份原文。"
        assert upload(t, filename, body)["action"] == "added"
    second = upload(t, "临时.md", ambiguous)["entry"]
    (other,) = [c for c in call(t, "library")["items"] if c["id"] != second["id"]]
    route = "library/" + other["id"]
    before = call(t, route, "PATCH", **consent(other), body="本人另记，待核。", favorite=True)

    path = write(t.folder / "批次.jsonl", *batches)
    source = grant(t, "grok_file", path)
    for attempt in range(2):
        stats = sync(t, source, "partial")
        assert "ambiguous_report" in stats["issues"]
        assert stats["failed"] == stats["missing"] == 1
        assert stats["added"] == 1 - attempt and stats["duplicates"] == 0
        assert call(t, route) == before
        assert call(t, "library/" + second["id"]) == second
        assert call(t, "news")["total"] == 1
        assert call(t, "library", source="grok_daily")["total"] == 1
        (gap,) = daily_progress.gaps(snapshot(t, source), daily.day(NINE))
        assert gap["missing"] == [position] and gap["received"] == 1

    assert upload(t, "独立.md", "原件已经独立更新。")["action"] == "updated"
    stats = sync(t, source)
    assert stats["missing"] == stats["added"] == 0 and stats["duplicates"] == 1
    assert call(t, "news")["total"] == 2 and call(t, "library")["total"] == 3
    assert call(t, "library", source="grok_daily")["total"] == 2
    assert not daily_progress.gaps(snapshot(t, source), daily.day(NINE))
    current = call(t, route)
    assert current["body"] == before["body"] and current["favorite"]
    assert len(current["sources"]) == 1
    proven = call(t, "library/" + second["id"] + "/evidence", source_id=source["id"])
    assert [s["relation"] for s in proven["sources"]] == ["supports"]
    assert sync(t, source)["checked"] == 0
    assert not t.state.accounts.calls
