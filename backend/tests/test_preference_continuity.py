"""FR8 across virtual daily deliveries, personal research, projects and two issues."""

import os
from datetime import datetime

import pytest
from library_support import (
    answer_message,
    call,
    consent,
    grant,
    project,
    sync,
    user_message,
    write_export,
)
from sqlalchemy import select
from test_grok_daily import MINUTE, NINE, A, E, deliver
from test_insights import accept
from test_preferences import save, toggle
from test_research import CROSS, DELAY, MATERIAL

from app.models.briefs import Issue, PairGrant, Phone
from app.models.library import (
    AppDiscovery,
    Edition,
    Entry,
    Origin,
    Project,
    ProjectEvent,
    Source,
    SyncRun,
)
from app.models.tables import Job
from app.services import projects

NOON, EVENING = NINE + 180 * MINUTE, NINE + 540 * MINUTE


@pytest.fixture
def local_clock(t, monkeypatch):
    class VirtualDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls.fromtimestamp(t.now / 1000, tz=tz)

    # The scheduler uses t.now, while library timestamps and project cards also
    # use their own system clocks. Keep all three on the same virtual day.
    monkeypatch.setattr("time.time_ns", lambda: t.now * 1_000_000)
    monkeypatch.setattr(projects, "datetime", VirtualDateTime)
    return t


def test_cross_topic_with_both_terms_matches_home_ranking(local_clock):
    t = local_clock
    accept(t, A, E.replace("增加标点", "夜间增加标点"))
    preferred = save(t, prefer=["标点"], reduce=["夜间"])
    (story,) = [s for s in call(t, "home")["daily"] if "标点" in s["evidence"]["excerpt"]]
    assert story["assessment"]["preference"] == "reduce"
    assert story["evidence"]["id"] not in call(t, "home")["recommended"]
    order = ["弦音-2.0", "弦音-2.1"]
    order_news = [g["topic"] for g in call(t, "news")["groups"]]
    order_live = [r["topic"] for r in call(t, "briefs")["news"]]
    t.now = NOON
    assert t.state.scheduler.publish() == 1
    order_noon = [r["topic"] for r in call(t, "briefs", cutoff=NOON)["news"]]
    assert (order_news, order_live, order_noon) == (order, order, order)
    call(t, "preferences", "DELETE", **consent(preferred))
    assert [g["topic"] for g in call(t, "news")["groups"]] == order[::-1]
    assert [r["topic"] for r in call(t, "briefs", cutoff=NOON)["news"]] == order


def test_explicit_save_and_enable_after_pause_uses_only_confirmed_new_choices(local_clock):
    t = local_clock
    accept(t, A, E)
    save(t, days=10, prefer=["标点"])
    toggle(t, True)
    assert call(t, "projects")["horizon_days"] == 7
    assert not call(t, "news")["personalized"]
    edited = save(t, days=1, prefer=["字幕"])
    assert edited["state"] == "active" and edited["prefer"] == ["字幕"]
    assert call(t, "projects")["horizon_days"] == 1
    assert call(t, "news")["groups"][0]["topic"] == "弦音-2.0"


def protected_rows(t):
    """Compare facts, research and local authorizations outside the preference table."""
    with t.state.db() as db:
        tables = (Source, SyncRun, Entry, Origin, Edition, Project, ProjectEvent)
        result = [db.execute(select(table.__table__).order_by(table.id)).all() for table in tables]
        for table in (PairGrant, Phone, Job):
            assert db.scalar(select(table.id)) is None
        assert not db.scalar(select(AppDiscovery.scan_enabled))
        return result


def check_archive(t, expected):
    page = call(t, "library", category="question", source="orca")
    assert page["total"] == len(expected)
    assert {r["title"]: r["excerpt"] for r in page["items"]} == expected
    for title, answer in expected.items():
        (row,) = call(t, "library", q=title)["items"]
        assert call(t, "library/" + row["id"])["body"] == answer


def issue_content(t, cutoff):
    issue = call(t, "briefs", cutoff=cutoff)
    return issue["news"], issue["actions"], issue["items"]


def test_manual_pause_and_clear_across_collection_noon_evening_and_readback(local_clock):
    t = local_clock
    t.now = NINE
    selected = project(t, "字幕检查", due="2027-01-09", next_step="核对样本")
    project(t, "候选项目", follow=False, due="2027-01-02")
    assert call(t, "preferences")["state"] == "empty"
    assert call(t, "library", q="书挡")["total"] == 0
    assert call(t, "preferences")["version"] == 0
    save(t, prefer=["字幕"], reduce=["书挡", "标点"], days=10)
    morning_source = accept(t, A, E)
    paused_source = call(
        t, "sources/" + morning_source["id"], "PATCH", **consent(morning_source), enabled=False
    )
    assert not paused_source["enabled"]

    # Archive previously unseen non-AI research while a matching reduce rule is active.
    research = {CROSS: MATERIAL, "如何比较语音模型的延迟？": DELAY}
    path = t.folder / "research.json"

    def write_questions():
        rows = []
        for i, (title, body) in enumerate(research.items()):
            rows.extend((user_message(title, str(i)), answer_message(body, str(i))))
        write_export(path, rows)
        os.utime(path, (t.now / 1000, t.now / 1000))

    write_questions()
    source = grant(t, "orca_export", path)
    assert sync(t, source)["added"] == 2
    check_archive(t, research)
    snapshot = protected_rows(t)
    assert call(t, "briefs")["actions"][0]["near"]
    assert call(t, "projects")["projects"][0]["bucket"] == "upcoming"
    assert call(t, "projects/" + selected["id"])["bucket"] == "upcoming"
    t.now = NOON
    assert t.state.scheduler.publish() == 1
    morning = issue_content(t, NOON)
    assert [r["topic"] for r in morning[0]] == ["弦音-2.0", "弦音-2.1"]
    assert len(morning[1]) == 1 and morning[1][0]["near"]
    assert {item["title"] for item in morning[2]} == set(research)
    t.now += MINUTE
    save(t, prefer=["标点"], reduce=["书挡"], days=20)
    paused = toggle(t, True)
    assert not call(t, "briefs")["actions"][0]["near"]
    assert call(t, "projects")["projects"][0]["bucket"] == "later"
    assert call(t, "projects/" + selected["id"])["bucket"] == "later"
    assert not call(t, "news")["personalized"]
    assert all(s["assessment"]["preference"] == "neutral" for s in call(t, "home")["daily"])
    assert issue_content(t, NOON) == morning
    check_archive(t, research)
    assert protected_rows(t) == snapshot

    # A second delivery and an additional non-AI question while preferences are paused.
    t.now += MINUTE
    path_pm = deliver(
        t.folder / "afternoon.md", A.replace("2.0", "3.0"), E.replace("2.1", "3.1"), at=t.now
    )
    assert sync(t, grant(t, "grok_file", path_pm))["added"] == 1
    research["书挡用哪种木材耐磨？"] = "应比较木材硬度和纹理，避免选用容易开裂的材料。"
    write_questions()
    assert sync(t, source)["added"] == 1
    snapshot = protected_rows(t)
    check_archive(t, research)
    t.now = EVENING
    assert t.state.scheduler.publish() == 1
    evening = issue_content(t, EVENING)
    assert [r["topic"] for r in evening[0]] == ["弦音-3.1", "弦音-3.0"]
    assert not evening[1][0]["near"] and evening[1][0]["due"] == selected["due"]
    assert [item["title"] for item in evening[2]] == ["书挡用哪种木材耐磨？"]
    cleared = call(t, "preferences", "DELETE", **consent(paused))
    assert cleared["state"] == "empty" and not cleared["prefer"] and not cleared["reduce"]
    assert call(t, "home")["preferences"] == cleared
    for _ in range(2):
        assert t.state.scheduler.publish() == 0
        assert issue_content(t, NOON) == morning and issue_content(t, EVENING) == evening
        check_archive(t, research)
        assert protected_rows(t) == snapshot
    assert not t.state.accounts.calls
    assert call(t, "preferences") == cleared
    with t.state.db() as db:
        assert list(db.scalars(select(Issue.cutoff).order_by(Issue.cutoff))) == [NOON, EVENING]
