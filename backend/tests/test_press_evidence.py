"""An archived brief must not borrow a later daily as its supporting source."""

import pytest
from library_support import call, consent, grant, sync
from test_brief_issues import NOON, publish
from test_daily_provenance import PERSONAL, ingest
from test_grok_daily import MINUTE, B, C, E, deliver

from app.core.config import OWNER
from app.services import briefs, library


def issue_views(t):
    desk = call(t, "briefs", cutoff=NOON)
    with t.state.db() as db:
        phone = briefs.reading(db, OWNER, cutoff=NOON, now=t.now).model_dump(mode="json")
    return desk["news"], phone["news"]


def independent(t, at):
    # The file has an earlier date. Its local receipt determines eligibility.
    t.now = at
    path = deliver(t.folder / "独立复核.md", B, E)
    grant_info = grant(t, "grok_file", path)
    assert sync(t, grant_info)["added"] == 1
    return path, grant_info


def assert_quote(views, *, supported):
    for rows in views:
        items = [r for r in rows if "220" in r["excerpt"]]
        if supported:
            (item,) = items
            assert item["state"] == "available" and item["url"] == "https://test.example/result"
        else:
            assert not items
            (hidden,) = rows
            assert hidden["state"] == "corrected"
            assert not any(hidden[name] for name in ("title", "source", "url", "excerpt"))


@pytest.mark.parametrize("offset", [-1, 0, MINUTE])
@pytest.mark.parametrize("change", ["delete", "edit", "amend"])
def test_archived_article_requires_support_before_its_own_cutoff(t, monkeypatch, offset, change):
    monkeypatch.setattr(library, "now_ms", lambda: t.now)
    source, path, entry = ingest(t)
    if offset < 0:
        independent(t, NOON + offset)
    assert publish(t, NOON) == 1
    before = issue_views(t)
    assert_quote(before, supported=True)
    if offset >= 0:
        independent(t, NOON + offset)
        # The timely original is still valid alongside the late copy.
        assert issue_views(t) == before

    t.now += MINUTE
    route = "library/" + entry["id"]
    if change == "delete":
        call(t, route, "DELETE", **consent(entry))
    elif change == "edit":
        call(t, route, "PATCH", **consent(entry), body=entry["body"].replace(B, PERSONAL))
    else:
        deliver(path, C, at=t.now)
        assert sync(t, source)["updated"] == 1

    assert call(t, "news", q="220")["total"] == 1
    assert_quote(issue_views(t), supported=offset < 0)
    assert not t.state.accounts.calls


def test_reactivation_is_not_continuous_support(t):
    source, path, _ = ingest(t)
    assert publish(t, NOON) == 1
    independent(t, NOON)
    for line in (C, B):
        t.now += MINUTE
        deliver(path, line, at=t.now)
        assert sync(t, source)["updated"] == 1
        assert call(t, "news", q="220")["total"] == 1
        assert_quote(issue_views(t), supported=False)


def test_late_replay_of_an_unchanged_daily_does_not_lose_its_receipt(t):
    source, path, _ = ingest(t)
    assert publish(t, NOON) == 1
    t.now += MINUTE
    deliver(path, B, at=t.now)
    assert sync(t, source)["duplicates"] == 1
    assert_quote(issue_views(t), supported=True)


@pytest.mark.parametrize("offset", [-1, 0, MINUTE])
def test_catch_up_issue_applies_cutoff_before_pagination(t, offset):
    _, _, entry = ingest(t)
    independent(t, NOON + offset)
    t.now = NOON + 2 * MINUTE
    call(t, "library/" + entry["id"], "DELETE", **consent(entry))
    assert call(t, "news", q="220")["total"] == 1
    assert publish(t, t.now) == 1
    for rows in issue_views(t):
        assert len(rows) == (2 if offset < 0 else 0)
        assert any("220" in r["excerpt"] for r in rows) == (offset < 0)
