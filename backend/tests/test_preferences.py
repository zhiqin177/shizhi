"""Explicit, reversible reading choices can reorder but never expand collection."""

from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from library_support import call, consent, project
from sqlalchemy import func, select
from test_brief_issues import add, titles
from test_grok_daily import MINUTE, NINE, A, E
from test_insights import accept

from app.models.insights import Preference, PressLine
from app.models.library import SyncRun
from app.models.tables import Audit, Job


def save(t, **values):
    return call(t, "preferences", "PUT", **consent(call(t, "preferences")), **values)


def toggle(t, paused):
    return call(t, "preferences/pause", "POST", **consent(call(t, "preferences")), paused=paused)


@pytest.mark.parametrize(
    "bad",
    [
        {},
        {"prefer": [""]},
        {"prefer": ["   "]},
        {"prefer": ["甲", "甲"]},
        {"prefer": ["GPT"], "reduce": ["ｇｐｔ"]},
        {"prefer": ["a", "b", "c", "d", "e", "f", "g"]},
        {"reduce": ["提问，自动收录"]},
        {"prefer": ["领域" * 17]},
        {"days": -1},
        {"days": 31},
        {"days": True},
        {"days": "7"},
        {"days": 1, "profile": True},
        {"prefer": ["阅读"], "confirm": False},
        {"days": 0, "confirm": 1},
        {"days": 4, "version": False},
    ],
)
def test_preferences_reject_unsafe_or_ambiguous_choices(t, bad):
    call(t, "preferences", "PUT", 422, **{"confirm": True, "version": 0, **bad})
    assert call(t, "preferences")["state"] == "empty"


def test_edit_pause_resume_clear_and_stale_versions(t):
    original = call(t, "preferences")
    assert original["version"] == 0 and original["default_days"] == 7
    call(t, "preferences", "PUT", 409, version=1, confirm=True, days=1)
    values = save(t, prefer=["语音模型"], reduce=["图像"], days=2)
    assert values["state"] == "active" and values["confirmed_at"] == t.now and "本人" in values["basis"]
    call(t, "preferences", "PUT", 409, **consent(original), days=7)
    t.now += MINUTE
    edited = save(t, prefer=["访谈"])
    assert edited["prefer"] == ["访谈"] and not edited["reduce"] and edited["days"] is None
    paused = toggle(t, True)
    assert paused["state"] == "paused" and paused["prefer"] == ["访谈"]
    call(t, "preferences", "DELETE", 409, **consent(edited))
    assert toggle(t, False)["state"] == "active"
    call(t, "preferences/pause", "POST", 409, **consent(paused), paused=True)
    latest = call(t, "preferences")
    cleared = call(t, "preferences", "DELETE", **consent(latest))
    assert cleared == {**original, "version": latest["version"] + 1}
    for path, method, params in [
        ("preferences", "DELETE", {}),
        ("preferences/pause", "POST", {"paused": True}),
    ]:
        call(t, path, method, 409, **consent(cleared), **params)
    call(t, "preferences", "PUT", 409, **consent(original), days=1)
    with t.state.db() as db:
        pref = db.scalar(select(Preference))
        assert not pref.confirmed_at and not pref.prefer and not pref.reduce and pref.days is None
        assert "访谈" not in str(
            [(row.action, row.result, row.job_id) for row in db.scalars(select(Audit))]
        )


def test_news_order_restores_without_losing_items_or_rerunning_collection(t):
    accept(t, A, E)

    def live():
        return [r["topic"] for r in call(t, "briefs")["news"]]

    default = ["弦音-2.1", "弦音-2.0"]
    assert live() == default
    assert [g["topic"] for g in call(t, "news")["groups"]] == default
    assert not call(t, "news")["personalized"]
    save(t, prefer=["字幕", "个人专属偏好"], reduce=["增加标点"])
    assert live() == default[::-1]
    assert call(t, "news")["personalized"]
    assert [g["topic"] for g in call(t, "news")["groups"]] == default[::-1]
    query = call(t, "news", q="弦音")
    assert not query["personalized"] and [g["topic"] for g in query["groups"]] == default
    assert call(t, "library", q="标点")["total"] == 1
    assert "个人专属偏好" not in str(call(t, "briefs"))
    toggle(t, True)
    assert live() == default
    toggle(t, False)
    assert live() == default[::-1]
    t.now = NINE + 180 * MINUTE
    assert t.state.scheduler.publish() == 1
    before = call(t, "briefs", cutoff=t.now)
    assert [r["topic"] for r in before["news"]] == default[::-1]
    call(t, "preferences", "DELETE", **consent(call(t, "preferences")))
    assert call(t, "briefs", cutoff=t.now) == before
    assert [g["topic"] for g in call(t, "news")["groups"]] == default
    with t.state.db() as db:
        assert db.scalar(select(func.count()).select_from(SyncRun)) == 1
        assert not db.scalar(select(Job)) and not t.state.accounts.calls
        assert all("个人专属偏好" not in str(vars(row)) for row in db.scalars(select(PressLine)))


def test_sort_across_pages_limited_to_live_knowledge(t):
    t.now = NINE
    for index in range(24):
        add(t.state, "笔记" + str(index).zfill(2), NINE - 1000 + index)
    assert titles(t)[0] == "笔记23"
    save(t, prefer=["笔记00"], reduce=["笔记23"])
    one = call(t, "briefs")
    two = call(t, "briefs", offset=20)
    result = [item["title"] for item in one["items"] + two["items"]]
    assert len(set(result)) == one["total"] == 24
    assert result[0] == "笔记00" and result[-1] == "笔记23"
    assert call(t, "library", q="笔记23")["total"] == 1
    t.now += 180 * MINUTE
    t.state.scheduler.publish()
    assert titles(t, t.now) == result[:20]
    toggle(t, True)
    assert titles(t, t.now) == result[:20]


def test_days_only_alter_badges_never_dates_or_unconfirmed_projects(t):
    today = date.fromisoformat(call(t, "projects")["today"])
    for name, delta in [("以前", -1), ("今天", 0), ("以后", 5), ("将来", 19)]:
        project(t, name, due=(today + timedelta(days=delta)).isoformat())
    project(t, "未定")

    def buckets():
        return {row["name"]: row["bucket"] for row in call(t, "projects")["projects"]}

    baseline = buckets()
    assert baseline == {
        "以前": "overdue",
        "今天": "today",
        "以后": "upcoming",
        "将来": "later",
        "未定": "undated",
    }
    snapshot = [(p["due"], p["version"]) for p in call(t, "projects")["projects"]]
    save(t, days=0)
    assert buckets() == {**baseline, "以后": "later"} and call(t, "projects")["horizon_days"] == 0
    save(t, days=30)
    assert buckets() == {**baseline, "将来": "upcoming"}
    toggle(t, True)
    assert buckets() == baseline
    assert [(p["due"], p["version"]) for p in call(t, "projects")["projects"]] == snapshot


def test_published_alerts_are_as_of_cutoff(t, monkeypatch):
    # The scheduler below is frozen at 2026-12-31. ProjectEvent's ORM default
    # otherwise uses wall time, placing this fixture after its own publication.
    # Patch this model's reference only, never the process or its timeouts.
    monkeypatch.setattr("app.models.library.time", SimpleNamespace(time_ns=lambda: t.now * 1_000_000))
    project(t, "字幕", due="2027-01-09")
    project(t, "不跟进", follow=False, due="2027-01-02")
    assert call(t, "briefs")["actions"][0]["confirmed_at"] == t.now
    assert not call(t, "briefs")["actions"][0]["near"]
    save(t, days=10)
    assert len(call(t, "briefs")["actions"]) == 1 and call(t, "briefs")["actions"][0]["near"]
    t.now = NINE + 180 * MINUTE
    assert t.state.scheduler.publish() == 1
    save(t, days=0)
    assert not call(t, "briefs")["actions"][0]["near"]
    assert call(t, "briefs", cutoff=t.now)["actions"][0]["near"]
