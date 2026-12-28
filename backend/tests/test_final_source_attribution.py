"""Desktop labels derive from the retained receipt, never a filename or account."""

import os

import pytest
from library_support import grant, sync
from sqlalchemy import select
from test_final_nested_receipt import FIRST, GAP, LAST, TEXT, TOPICS
from test_final_news_original import NUMBERED, receive
from test_grok_daily import MINUTE, NINE
from test_reading_feed import detail, page

from app.core.config import OWNER
from app.models.library import Entry, Origin, Source, now_ms
from app.repositories.owned import writing
from app.services.research import digest


@pytest.mark.parametrize(
    ("kind", "title", "label"),
    [("grok_file", "松堤观察", "指定文件"), ("grok_folder", "松堤日报", "专用文件夹")],
)
def test_unbranded_desktop_delivery(t, kind, title, label):
    path = t.folder / "fictional-private-name.md"
    body = "# " + title + "\n\n" + TOPICS
    path.write_text(body, encoding="utf8")
    os.utime(path, ((NINE - MINUTE) / 1000,) * 2)
    source = grant(t, kind, path if kind == "grok_file" else t.folder)
    t.now = NINE
    assert sync(t, source)["added"] == 1
    with writing(t.state.db) as db:
        db.get(Source, source["id"]).label = "sample-account@example.invalid"
        receipt = db.scalars(select(Origin).where(Origin.source_id == source["id"])).one()
        assert receipt.kind == "grok_daily"
        eid = receipt.entry_id

    result = page(t, daily_only=True)
    rows = {item["title"]: item for item in result["items"]}
    assert len(result["items"]) == 3 and set(rows) == {FIRST, GAP, LAST}
    for name, row in rows.items():
        assert row["source"].startswith(label + " · ")
        proof = row["daily_original"]
        assert proof["report"]["id"] == eid and proof["report"]["title"] == title
        opened = detail(t, row["key"], daily_only=True, snapshot=result["snapshot"])
        assert opened["item"] == row and opened["article_evidence"]["source"] == label
        for private in ("Grok", "fictional-private-name", "sample-account", source["id"]):
            assert private not in str(opened)
        if name == GAP:
            assert proof["state"] == "missing" and not proof["text"]
            assert opened["daily_edition_id"] is None
        elif name == FIRST:
            assert proof["state"] == "available" and proof["text"] == TEXT
            assert proof["url"] == "https://public.example/voice"
    assert path.read_text(encoding="utf8") == body
    assert not t.state.accounts.calls


@pytest.mark.parametrize(
    ("kind", "reason", "label"),
    [
        ("grok_daily", "same", "Grok Bot 日报"),
        ("grok_file", "different", "每日资讯"),
        ("grok_folder", "other_owner", "Grok Bot 日报"),
        ("grok_folder", "old_body", "Grok Bot 日报"),
        ("reports", "ordinary", "Grok Bot 日报"),
    ],
)
def test_only_matching_daily_receipts_affect_attribution(user, kind, reason, label):
    eid, _ = receive(user, NUMBERED)
    with writing(user.state.db) as db:
        entry = db.get(Entry, eid)
        extra = Source(
            owner_id="another-owner" if reason == "other_owner" else OWNER,
            kind=kind,
            identity=digest("synthetic", reason),
            label="fictional-account",
        )
        db.add(extra)
        db.flush()
        db.add(
            Origin(
                owner_id=OWNER,
                entry_id=eid,
                source_id=extra.id,
                kind="grok_daily",
                fingerprint=digest("synthetic-receipt", reason),
                locator="synthetic-private-label",
                observed_at=now_ms() - 1,
                digest=digest("other-body") if reason == "old_body" else entry.digest,
            )
        )
    rows = page(user, daily_only=True)["items"]
    assert len(rows) == 2
    for row in rows:
        assert row["source"].startswith(label + " · ")
        assert row["daily_original"]["state"] == "available"
        opened = detail(user, row["key"], daily_only=True)
        assert opened["article_evidence"]["source"] == label and opened["item"] == row
        assert "synthetic-private-label" not in str(opened) and "fictional-account" not in str(opened)


def test_unverified_source_gets_no_brand_or_original(user):
    receive(user, NUMBERED)
    with writing(user.state.db) as db:
        db.scalar(select(Source)).kind = "reports"
    rows = page(user, daily_only=True)["items"]
    assert len(rows) == 2
    for row in rows:
        original = row["daily_original"]
        assert original["state"] == "missing" and not original["text"] and not original["report"]
        assert row["source"].startswith("每日资讯 · ")
        opened = detail(user, row["key"], daily_only=True)
        assert opened["article_evidence"]["source"] == "每日资讯"
        assert not opened["daily_edition_id"]
