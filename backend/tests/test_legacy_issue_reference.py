"""Negative controls for frozen 0006 responses, plus two in-process fixture devices."""

from copy import deepcopy

import pytest
from library_support import call, grant, sync
from test_brief_issues import EVENING, NOON
from test_evidence_continuity import NEW, OLD, PERSONAL, REPORT, change
from test_grok_daily import MINUTE, deliver
from test_phone_continuity import (
    assert_exact_reading,
    endpoints,
    previous_issue,
    project_clock,
)
from test_reading_devices import approve, approve_migrated, scanned, send


@pytest.mark.parametrize(
    "fault",
    [
        "count",
        "order",
        "duplicate",
        "extra",
        "missing",
        "history",
        "cursor",
        "minute",
        "omitted-false",
        "boolean-as-number",
        "project-field",
        "source",
        "private",
    ],
)
def test_full_response_rejects_one_difference(fault):
    expected = previous_issue("two-editions", NOON)
    actual = deepcopy(expected)
    first, second = actual["news"]
    assert first != second
    if fault == "count":
        actual["news_total"] += 1
    elif fault == "order":
        actual["news"].reverse()
    elif fault == "duplicate":
        actual["news"][1] = deepcopy(first)
    elif fault == "extra":
        actual["news"].append(deepcopy(first))
    elif fault == "missing":
        actual["news"].pop()
    elif fault == "history":
        actual["history"].reverse()
    elif fault == "cursor":
        actual["news_offset"] += 1
    elif fault == "minute":
        second["stated_time"] = False
    elif fault == "omitted-false":
        assert actual.pop("more_history") is False
    elif fault == "boolean-as-number":
        actual["more_history"] = 0
        assert actual == expected
    elif fault == "project-field":
        actual["actions"] = previous_issue("practice-editions", NOON)["actions"]
    elif fault == "source":
        first["source"] = "仅供本机核对"
    elif fault == "private":
        actual["personal"] = "本机备注"
    with pytest.raises(AssertionError):
        assert_exact_reading(actual, expected)


def test_edited_news_does_not_identify_the_reviewer_or_unlock_a_public_copy(
    paths, tmp_path, monkeypatch
):
    clock = project_clock(monkeypatch)
    with endpoints(paths, clock, monkeypatch) as t:
        old = scanned(t)
        approve_migrated(t, old)
        modern = scanned(t)
        approve(t, modern)
        sync(t, grant(t, "grok_file", deliver(tmp_path / "日报.md", REPORT)))
        (row,) = call(t, "news")["groups"][0]["evidence"]
        clock.now = NOON
        assert t.state.scheduler.publish() == 1
        clock.now += MINUTE
        change(t, row)
        clock.now = EVENING
        assert t.state.scheduler.publish() == 1
        desk = call(t, "briefs", cutoff=EVENING)
        assert NEW in desk["news"][0]["excerpt"]
        assert "本人核对" in desk["news"][0]["source"]
        for _ in range(2):
            prev = send(t, old, cutoff=EVENING)
            current = send(t, modern, cutoff=EVENING)
            assert not any(
                text in str(reply)
                for text in (OLD, NEW, PERSONAL, "本人核对", "核对结果")
                for reply in (prev, current)
            )
            assert prev["news_total"] == current["news_total"] == 1
            (notice,) = prev["news"]
            assert notice["url"] == row["url"]
            assert notice["title"] == notice["topic"] == "弦音-2.0"
            assert notice["source"] == "Grok Bot 日报"
            assert notice["excerpt"] == "请在电脑上核对这条资讯。"
            assert notice["method"] == notice["step"] == ""
            assert "stated_time" not in notice
            (hidden,) = current["news"]
            assert hidden["state"] == "corrected"
            assert not any(hidden[k] for k in ("source", "url", "title", "excerpt", "method", "step"))
            for op in ("feed", "news"):
                send(t, old, op, 401, cutoff=EVENING)
                scoped = send(t, modern, op, cutoff=EVENING)
                assert not any(
                    marker in str(scoped)
                    for marker in (OLD, NEW, PERSONAL, row["url"], "本人核对", "核对结果")
                )
        assert send(t, old, "status") == {"paired": True}
        assert send(t, modern, "status") == {"paired": True}
