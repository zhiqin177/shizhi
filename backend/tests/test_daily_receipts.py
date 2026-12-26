"""A later correction must never revive an old misquotation or its approval."""

import pytest
from library_support import call, grant, sync, upload
from sqlalchemy import select
from test_brief_issues import NOON
from test_daily_anchor_evidence import NEGATIVE, ONE, OTHER, POSITIVE, TWO, YES, add, local, stories
from test_daily_provenance import PERSONAL, legacy_projection, preview, prior_key
from test_grok_daily import MINUTE, NINE, deliver

from app.models.insights import Article, ArticleOrigin
from app.repositories.owned import writing
from app.services import library
from app.tools import daily


@pytest.mark.parametrize("folded", [False, True])
@pytest.mark.parametrize("other", ["none", "earlier", "later"])
def test_misread_old_anchor_cannot_be_retroactively_confirmed_by_source_update(
    paths, tmp_path, monkeypatch, folded, other
):
    path = tmp_path / "旧稿.md"
    blocks = daily.blocks
    with monkeypatch.context() as old:
        old.setattr(daily, "blocks", lambda s: (b.replace("[尚未]", "[]") for b in blocks(s)))
        with local(paths, NINE) as t:
            source = add(t, path, NEGATIVE, OTHER)
            if folded:
                with writing(t.state.db) as db:
                    for a in db.scalars(select(Article)):
                        a.fingerprint = prior_key(a)
            items = {s["url"]: s for s in stories(t)}
            assert items[ONE]["excerpt"] == YES
            if other == "earlier":
                add(t, tmp_path / "旁证.md", POSITIVE)
            prior = preview(t, items[ONE])
            old_receipt = items[ONE]["version"]
        with local(paths, NOON) as t:
            t.state.scheduler.publish()
            assert len(call(t, "briefs", cutoff=NOON)["news"]) == 2
    with local(paths, NOON + MINUTE) as t:
        timely = other == "earlier"
        assert {s["url"] for s in stories(t)} == ({ONE, TWO} if timely else {TWO})
        assert bool(call(t, "organizer/" + prior["id"])["materials"]) is timely
        if other == "later":
            add(t, tmp_path / "旁证.md", POSITIVE)
        deliver(path, POSITIVE, OTHER, at=t.now)
        assert sync(t, source)["updated"] == 1
        current = {s["url"]: s for s in stories(t)}
        assert current[ONE]["excerpt"] == YES and current[TWO] == items[TWO]
        issue = call(t, "briefs", cutoff=NOON)["news"]
        old_ready = bool(call(t, "organizer/" + prior["id"])["materials"])
        with t.state.db() as db:
            receipt = db.scalar(
                select(ArticleOrigin.created_at).where(
                    ArticleOrigin.article_id == items[ONE]["id"],
                    ArticleOrigin.entry_id == items[ONE]["origin_ids"][0],
                )
            )
        assert old_ready is timely
        assert sorted(r["state"] for r in issue) == [
            "available",
            "available" if timely else "corrected",
        ]
        assert receipt == t.now
        assert current[ONE]["version"] == old_receipt + int(not timely)
        assert preview(t, current[ONE])["materials"][0]["text"] == YES
        after = current[ONE]
        deliver(path, POSITIVE, OTHER, at=t.now + MINUTE)
        assert sync(t, source)["duplicates"] == 1
        assert {s["url"]: s for s in stories(t)}[ONE] == after
    with local(paths, NOON + 3 * MINUTE) as t:
        assert {s["url"]: s for s in stories(t)}[ONE] == after
        assert bool(call(t, "organizer/" + prior["id"])["materials"]) is timely
        assert call(t, "briefs", cutoff=NOON)["news"] == issue


def test_former_private_quote_is_not_validated_by_a_later_matching_source(t):
    _, old, preview_data = legacy_projection(t)
    (source,) = call(t, "sources")
    t.now += MINUTE
    deliver(t.folder / "日报.md", PERSONAL, at=t.now)
    assert sync(t, source)["updated"] == 1
    (row,) = stories(t)
    assert "315" in row["excerpt"]
    assert not call(t, "organizer/" + preview_data["id"])["materials"]
    assert row["version"] > old["version"]
    assert call(t, "briefs", cutoff=NOON)["news"][0]["state"] == "corrected"


def test_repeated_upload_cannot_reinstate_earlier_approval_when_source_was_absent(t, monkeypatch):
    monkeypatch.setattr(library, "now_ms", lambda: t.now)
    t.now = NINE
    file = deliver(t.folder / "手工原件.md", POSITIVE)
    body = file.read_text()
    assert upload(t, "日报同文.md", body)["action"] == "added"
    original = grant(t, "grok_file", file)
    assert sync(t, original)["duplicates"] == 1
    (before,) = stories(t)
    prior = preview(t, before)
    t.now = NOON
    assert t.state.scheduler.publish() == 1
    t.now += MINUTE
    assert upload(t, "日报同文.md", body.replace(POSITIVE, NEGATIVE))["action"] == "updated"
    assert not stories(t) and not call(t, "organizer/" + prior["id"])["materials"]
    t.now += MINUTE
    assert upload(t, "日报同文.md", body)["action"] == "updated"
    assert not call(t, "organizer/" + prior["id"])["materials"]
    assert call(t, "briefs", cutoff=NOON)["news"][0]["state"] == "corrected"
    t.now += MINUTE
    deliver(file, POSITIVE, at=t.now)
    sync(t, original)
    (restored,) = stories(t)
    assert restored["version"] > before["version"]
    assert not call(t, "organizer/" + prior["id"])["materials"]
    assert call(t, "briefs", cutoff=NOON)["news"][0]["state"] == "corrected"
