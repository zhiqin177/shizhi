"""Feed real news, methods and bookmarks responses to the desktop components."""

from library_support import call, consent, sync
from page_support import save_case
from sqlalchemy import select
from test_evidence_continuity import RECIPE, save
from test_grok_daily import MINUTE, F, deliver
from test_insights import accept
from test_news_versions import CASES, announcement, benchmark

from app.models.insights import Article
from app.repositories.owned import writing


def test_journal_responses(t):
    source = accept(t, announcement("2.0"), benchmark(*CASES[0]), F)
    pages = {
        "workspace": call(t, "workspace"),
        "projects": call(t, "projects"),
        "news": call(t, "news"),
        "exact": call(t, "news", q="星图 2.0"),
        "lead": call(t, "news", q="旧版"),
    }
    (pending,) = pages["lead"]["groups"]
    (row,) = pending["evidence"]
    assert row["kind"] == "lead" and not pending["references"]
    assert "暂无独立评测" in pages["exact"]["groups"][0]["gaps"]
    pages["rejected"] = call(
        t,
        "news/" + row["id"] + "/evidence",
        "PUT",
        422,
        **consent(row),
        kind="benchmark",
        topic=row["title"],
        facts=row["facts"],
    )
    assert pages["rejected"]["error"]["code"] == "mixed_version"
    save(t, row)
    pages["savedLead"] = call(t, "bookmarks")
    # An old build could save confirmation on the wrong model version.
    # Restore those fields only in this temporary database. Exercise the
    # current read path without changing either the source or the API body.
    with writing(t.state.db) as db:
        former = db.scalar(select(Article).where(Article.id == row["id"]))
        former.kind, former.topic = "benchmark", "星图-2.0"
        former.reviewed, former.version = True, 2
        former.facts = {**former.facts, "task": "个人曾经核对的任务"}
    pages["legacy"] = call(t, "news")
    pages["legacyLead"] = call(t, "news", q="旧版")
    pages["legacySaved"] = call(t, "bookmarks")
    (legacy,) = pages["legacyLead"]["groups"][0]["evidence"]
    assert legacy["kind"] == "lead" and not legacy["topic"] and legacy["reviewed"]
    assert pages["legacySaved"]["items"][0]["evidence"] == legacy

    practice = call(t, "news", channel="practice")["groups"][0]["evidence"][0]
    save(t, practice, recipe=RECIPE)

    # Replace the only origin, then restore it. Keep the user's original copy.
    for stage, lines in (("active", None), ("archived", ()), ("restored", (F,))):
        if lines is not None:
            t.now += MINUTE
            deliver(t.folder / "daily.md", announcement("2.0"), *lines, at=t.now)
            sync(t, source)
        pages[stage] = call(t, "methods")
        pages[stage + "Saved"] = call(t, "bookmarks")
        pages[stage + "Method"] = call(t, "methods", q=RECIPE["title"])
        pages[stage + "Mark"] = call(t, "bookmarks", q=RECIPE["title"])
        (mark,) = pages[stage + "Mark"]["items"]
        assert mark["evidence"]["archived"] == (stage == "archived")
        assert mark["method"] == pages[stage + "Method"]["items"][0]

    # Python slices facts at 240 code points. The final character uses two UTF-16 units.
    conditions = "同一设备" * 59 + "对照组🔬"
    assert len(conditions) == 240
    t.now += MINUTE
    deliver(t.folder / "daily.md", benchmark("3.0", conditions=conditions), at=t.now)
    sync(t, source)
    pages["boundary"] = call(t, "news")
    (row,) = pages["boundary"]["groups"][0]["evidence"]
    assert row["kind"] == "benchmark" and row["facts"]["conditions"] == conditions
    save(t, row)
    pages["boundarySaved"] = call(t, "bookmarks")
    call(
        t,
        "news/" + row["id"] + "/evidence",
        "PUT",
        **consent(row),
        kind="benchmark",
        topic=row["title"],
        facts={**row["facts"], "result": "复测为 4.3 毫秒"},
    )
    pages["verified"] = call(t, "news")
    save_case("news", pages)
