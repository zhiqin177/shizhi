"""Synthetic local dailies only. No account check, approved run or provider call."""

import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest
from library_support import call, consent, grant, sync, upload
from sqlalchemy import select
from test_brief_issues import NOON
from test_grok_daily import MINUTE, NINE, B, E, deliver

from app.core.config import OWNER
from app.models.insights import Article, ArticleOrigin
from app.models.library import Entry, Source, Suppression
from app.repositories.database import database
from app.repositories.owned import writing
from app.services import briefs, library, news
from app.services.daily_evidence import daily_checker
from app.services.organizer import InformationOrganizer
from app.services.research import digest, normalized
from app.tools import daily

PERSONAL = B.replace("220", "315")
HIGH = PERSONAL.replace("12 段录音", "5 MW 测试")
LOW = HIGH.replace("MW", "mW")


def prior_key(row):
    return digest(
        "grok-story",
        row.channel,
        row.url,
        normalized(row.title),
        normalized(row.excerpt),
        row.facts,
        row.published_at if row.stated_date else None,
    )


def ingest(t):
    t.now = NINE
    file = deliver(t.folder / "日报.md", B)
    source = grant(t, "grok_file", file)
    assert sync(t, source)["added"] == 1
    (card,) = call(t, "library")["items"]
    return source, file, call(t, "library/" + card["id"])


def article(t):
    (group,) = call(t, "news")["groups"]
    (item,) = group["evidence"]
    return item


def save(t, item):
    call(
        t,
        "bookmarks/" + item["id"],
        "PUT",
        version=0,
        article_version=item["version"],
        project_id=None,
        confirm=True,
    )


def preview(t, item, status=200):
    return call(
        t,
        "organizer/preview",
        "POST",
        status,
        items=[{"source": "article", "id": item["id"], "version": item["version"]}],
    )


def test_library_body_edit_stays_local_with_versions_and_removal(t):
    source, file, entry = ingest(t)
    original = article(t)
    save(t, original)
    prior = preview(t, original)
    t.now = NOON
    assert t.state.scheduler.publish() == 1
    route = "library/" + entry["id"]
    edited = call(t, route, "PATCH", body=entry["body"].replace(B, PERSONAL), **consent(entry))
    assert "315" in edited["body"] and "315" not in file.read_text()
    assert {call(t, route + "/versions/" + v["id"])["body"] for v in edited["versions"]} == {
        entry["body"],
        edited["body"],
    }
    assert call(t, "news")["total"] == 0 and not call(t, "home")["daily"]
    assert not call(t, "briefs")["news"]
    assert call(t, "briefs", cutoff=NOON)["news"][0]["state"] == "corrected"
    assert call(t, "bookmarks")["items"][0]["evidence"]["archived"]
    assert not call(t, "organizer/" + prior["id"])["materials"]
    with t.state.db() as db:
        assert list(db.scalars(select(Article.id))) == [original["id"]]
    t.now += MINUTE
    deliver(file, E, at=t.now)
    assert sync(t, source)["updated"] == 1
    current = call(t, route)
    assert current["body"] == edited["body"] and not call(t, "news")["total"]
    call(t, route, "DELETE", **consent(current))
    os.utime(file, ((t.now + 1) / 1000,) * 2)
    assert sync(t, source)["removed"] == 1
    assert call(t, "library")["total"] == call(t, "bookmarks")["total"] == 0
    assert call(t, "briefs", cutoff=NOON)["news"][0]["state"] == "withdrawn"


@pytest.mark.parametrize("change", [{"favorite": True}, {"title": "本人题名"}, {"tags": ["复测"]}])
def test_metadata_is_not_a_daily_body_replacement(t, change):
    _, _, entry = ingest(t)
    original = article(t)
    call(t, "library/" + entry["id"], "PATCH", **change, **consent(entry))
    assert article(t) == original
    assert "220" in preview(t, original)["materials"][0]["text"]


def test_restoring_the_same_source_body_reactivates_only_the_source_text(t):
    _, _, entry = ingest(t)
    original = article(t)
    route = "library/" + entry["id"]
    edited = call(t, route, "PATCH", body=entry["body"].replace(B, PERSONAL), **consent(entry))
    call(t, route, "PATCH", body=entry["body"], **consent(edited))
    restored = article(t)
    assert restored["id"] == original["id"] and restored["version"] > original["version"]
    assert "220" in preview(t, restored)["materials"][0]["text"]
    assert not call(t, "news", q="315")["total"]


def legacy_projection(t, replacement=PERSONAL):
    """Pre-fix state: a personal version supplied the article, bookmark and issue."""
    _, _, entry = ingest(t)
    body = entry["body"].replace(B, replacement)
    # Seed the old materialized projection independently of the current write guard.
    with writing(t.state.db) as db:
        db.get(Entry, entry["id"]).body = body
        items = daily.parts(body, entry["published_at"], t.now)
        ids = news._reconcile_chunk(db, OWNER, entry["id"], items, t.now)
        news.detach(db, OWNER, entry["id"], ids)
    item = article(t)
    assert "315" in item["excerpt"]
    save(t, item)
    prior = preview(t, item)
    t.now = NOON
    assert t.state.scheduler.publish() == 1
    with writing(t.state.db) as db:
        saved = db.get(Article, item["id"])
        saved.fingerprint = prior_key(saved)
        row = db.get(Entry, entry["id"])
        row.body = entry["body"]
        row.edits = {"body": body}
        library.revision(db, row, "manual", t.now, manual=True)
        row.touch()
    return entry, item, prior


@pytest.mark.parametrize("surface", ["news", "home", "bookmarks", "briefs", "preview"])
def test_preexisting_personal_projection_is_not_public_even_before_resync(t, surface):
    entry, item, prior = legacy_projection(t)
    if surface == "news":
        assert call(t, "news")["total"] == 0
        call(t, "news/" + item["id"], status=409)
    elif surface == "home":
        home = call(t, "home")
        assert not home["daily"] and home["daily_at"] is None
    elif surface == "bookmarks":
        (saved,) = call(t, "bookmarks")["items"]
        assert saved["evidence"]["archived"] and "Grok" not in saved["source"]
        assert saved["evidence"]["origin_ids"] == [entry["id"]] and "315" in saved["excerpt"]
    elif surface == "briefs":
        desk = call(t, "briefs", cutoff=NOON)
        with t.state.db() as db:
            portable = briefs.reading(db, OWNER, cutoff=NOON, now=t.now).model_dump(mode="json")
        for result in (desk, portable):
            assert result["news"][0]["state"] == "corrected" and "315" not in str(result["news"])
    else:
        assert preview(t, item, status=409)["error"]["code"] == "stale_preview"
        old = call(t, "organizer/" + prior["id"])
        assert not old["can_confirm"] and not old["materials"] and not old["approved_at"]
    with t.state.db() as db:
        ref = db.scalar(select(ArticleOrigin).where(ArticleOrigin.article_id == item["id"]))
        assert ref.current and "315" in db.get(Entry, entry["id"]).edits["body"]
    assert not t.state.accounts.calls


def test_independent_daily_can_still_support_same_article_but_only_its_own_link(t):
    edited, item, prior = legacy_projection(t)
    t.now += MINUTE
    second = deliver(t.folder / "独立日报.md", PERSONAL, E, at=t.now)
    source = grant(t, "grok_file", second)
    assert sync(t, source)["added"] == 1
    (other,) = call(t, "library", q="2.1")["items"]
    (supported,) = call(t, "news", q="315")["groups"][0]["evidence"]
    assert supported["id"] == item["id"] and supported["origin_ids"] == [other["id"]]
    assert "315" in preview(t, supported)["materials"][0]["text"]
    assert not call(t, "organizer/" + prior["id"])["materials"]
    assert call(t, "briefs", cutoff=NOON)["news"][0]["state"] == "corrected"
    (saved,) = call(t, "bookmarks")["items"]
    assert saved["evidence"]["origin_ids"] == [other["id"]] and not saved["evidence"]["archived"]
    call(t, "library/" + other["id"], "DELETE", **consent(other))
    assert not call(t, "news")["total"]
    (saved,) = call(t, "bookmarks")["items"]
    assert saved["evidence"]["archived"] and saved["evidence"]["origin_ids"] == [edited["id"]]


@pytest.mark.parametrize("first,second", [(HIGH, LOW), (LOW, HIGH)])
def test_independent_originals_with_distinct_units_keep_their_own_evidence(t, first, second):
    t.now = NINE
    sources = []
    for index, line in enumerate((first, second)):
        path = deliver(t.folder / f"{index}.md", line, at=t.now)
        source = grant(t, "grok_file", path)
        sources.append((path, source))
        assert sync(t, source)["added"] == 1
        t.now += MINUTE
    evidence = call(t, "news")["groups"][0]["evidence"]
    assert len(evidence) == 2
    for item in evidence:
        (key,) = item["origin_ids"]
        assert item["excerpt"] in call(t, "library/" + key)["body"]
        assert item["excerpt"] in preview(t, item)["materials"][0]["text"]
    call(t, "news/" + evidence[0]["id"], "DELETE", **consent(evidence[0]))
    for path, source in sources:
        os.utime(path, (t.now / 1000,) * 2)
        sync(t, source)
    assert article(t)["id"] == evidence[1]["id"]


def test_old_private_text_is_not_proven_by_differently_cased_public_text(t):
    _, item, prior = legacy_projection(t, HIGH)
    t.now += MINUTE
    path = deliver(t.folder / "独立日报.md", LOW, at=t.now)
    assert sync(t, grant(t, "grok_file", path))["added"] == 1
    live = article(t)
    assert live["id"] != item["id"] and "5 mW" in preview(t, live)["materials"][0]["text"]
    assert not call(t, "organizer/" + prior["id"])["materials"]
    assert call(t, "briefs", cutoff=NOON)["news"][0]["state"] == "corrected"
    (saved,) = call(t, "bookmarks")["items"]
    assert saved["evidence"]["archived"] and "5 MW" in saved["excerpt"]


@pytest.mark.parametrize("extra", ["", "\n" + HIGH.replace("/result", "/other")])
def test_legacy_link_to_a_different_unit_is_not_evidence_when_the_original_is_gone(t, extra):
    t.now = NINE
    path = deliver(t.folder / "日报.md", HIGH)
    source = grant(t, "grok_file", path)
    sync(t, source)
    old = article(t)
    save(t, old)
    prior = preview(t, old)
    t.now = NOON
    assert t.state.scheduler.publish() == 1
    with writing(t.state.db) as db:
        # Simulate an older import whose folded story key silently retained HIGH.
        row = db.get(Article, old["id"])
        row.fingerprint = prior_key(row)
        entry = db.get(Entry, old["origin_ids"][0])
        entry.body = entry.body.replace(HIGH, LOW + extra)
    assert call(t, "news")["total"] == 0 and not call(t, "home")["daily"]
    assert call(t, "bookmarks")["items"][0]["evidence"]["archived"]
    assert not call(t, "organizer/" + prior["id"])["materials"]
    assert call(t, "briefs", cutoff=NOON)["news"][0]["state"] == "corrected"
    preview(t, old, status=409)


def test_one_report_corrects_the_unit_and_can_revert_a_personal_rewrite(t):
    t.now = NINE
    path = deliver(t.folder / "日报.md", HIGH)
    source = grant(t, "grok_file", path)
    sync(t, source)
    high = article(t)
    prior = preview(t, high)
    t.now += MINUTE
    deliver(path, LOW, at=t.now)
    assert sync(t, source)["updated"] == 1
    low = article(t)
    assert low["id"] != high["id"] and "5 mW" in low["excerpt"]
    assert not call(t, "organizer/" + prior["id"])["materials"]
    route = "library/" + low["origin_ids"][0]
    entry = call(t, route)
    edit = call(t, route, "PATCH", body=entry["body"].replace(LOW, HIGH), **consent(entry))
    assert call(t, "news")["total"] == 0
    call(t, route, "PATCH", body=entry["body"], **consent(edit))
    restored = article(t)
    assert restored["id"] == low["id"] and "5 mW" in preview(t, restored)["materials"][0]["text"]


def test_preparation_rechecks_the_actual_item_even_with_an_unchanged_version(t, monkeypatch):
    _, _, entry = ingest(t)
    item = article(t)
    prior = preview(t, item)
    with writing(t.state.db) as db:
        # A stale projection can have a valid-looking title, excerpt and URL,
        # with the actual benchmark conditions belonging to a different item.
        row = db.get(Entry, entry["id"])
        row.body = row.body.replace("同一手机", "另一台手机")
    preview(t, item, status=409)
    assert not call(t, "organizer/" + prior["id"])["materials"]
    monkeypatch.setattr(InformationOrganizer, "run", lambda *_: pytest.fail("unexpected dispatch"))
    call(
        t,
        "organizer/" + prior["id"] + "/confirm",
        "POST",
        409,
        confirm=True,
        revision=prior["revision"],
    )
    assert not call(t, "organizer/" + prior["id"])["approved_at"]
    assert not t.state.accounts.calls


@pytest.mark.parametrize(
    "line",
    [B, B.replace("｜", "\n"), B.replace("12 段录音", "截断测试" * 100)],
)
def test_prior_report_keeps_valid_grouped_or_shortened_evidence(t, line):
    t.now = NINE
    path = deliver(t.folder / "日报.md", line)
    assert sync(t, grant(t, "grok_file", path))["added"] == 1
    item = article(t)
    with writing(t.state.db) as db:
        row = db.get(Article, item["id"])
        row.fingerprint = prior_key(row)
    assert article(t)["id"] == item["id"] and call(t, "home")["daily"]
    with writing(t.state.db) as db:
        entry = db.get(Entry, item["origin_ids"][0])
        entry.body = entry.body.replace("/result", "/result-other")
    assert not call(t, "news")["total"] and not call(t, "home")["daily"]
    preview(t, item, status=409)


def test_proof_cache_is_scoped_to_source_content_owner_and_instance(monkeypatch):
    (row,) = daily.parts(HIGH, NINE, NOON)
    args = (NINE, NOON, prior_key(row), row.title, row.excerpt, row.url, row.channel)
    parse = daily.parts
    lengths = []

    def counted(body, stamp, now):
        lengths.append(len(body))
        return parse(body, stamp, now)

    monkeypatch.setattr(daily, "parts", counted)
    check = daily_checker(capacity=6)
    for owner in ("a", "a", "b"):
        assert check(owner, HIGH.encode(), *args)
    assert len(lengths) == 2
    assert daily_checker()("a", HIGH.encode(), *args)
    assert len(lengths) == 3
    assert not check("a", LOW.encode(), *args)
    assert not check("a", b"\xff", *args)
    assert not check("a", HIGH.encode(), *args[:-2], "https://test.example/other", row.channel)
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = pool.map(
            lambda line: check("a", line.encode(), *args),
            (HIGH, LOW, HIGH.replace("/result", "/other")) * 10,
        )
        assert list(results) == [True, False, False] * 10


@pytest.mark.parametrize("encoding", ["UTF-8", "UTF-16le", "UTF-16be"])
def test_legacy_evidence_survives_reopening_a_database_in_its_storage_encoding(tmp_path, encoding):
    with closing(sqlite3.connect(tmp_path / "shizhi.sqlite3")) as conn:
        conn.execute("PRAGMA encoding='" + encoding + "'")
        # SQLite persists its chosen encoding with the first schema write.
        conn.execute("CREATE TABLE fixture(value TEXT)")
    body = HIGH.replace("5 MW", "🌲 5 MW")
    with database(tmp_path) as factory, writing(factory) as db:
        source = Source(owner_id=OWNER, kind="grok_file", identity="source", label="虚构")
        db.add(source)
        db.flush()
        report = daily.Report("a", "虚构日报", body, NINE)
        assert library.put_daily(db, OWNER, source, report, NINE) == "added"
        row = db.scalar(select(Article))
        row.fingerprint = prior_key(row)

    with database(tmp_path) as factory, factory() as db:
        sql = db.connection().exec_driver_sql
        assert sql("PRAGMA encoding").scalar() == encoding
        assert sql("SELECT CAST(body AS BLOB) FROM library_entries").scalar() == body.encode(encoding)
        row = db.scalar(select(Article))
        fields = (row.fingerprint, row.title, row.excerpt, row.url, row.channel)
        args = (OWNER, b"\xff", NINE, NINE, *fields)
        assert sql("SELECT daily_support(?,?,?,?,?,?,?,?,?)", args).scalar() == 0
        assert db.scalar(select(Article.id).where(news.active_article(OWNER))) == row.id
        assert news.supports_excerpt(db, OWNER, row)
        db.scalar(select(Entry)).body = body.replace("MW", "mW")
        assert not news.supports_excerpt(db, OWNER, row)


def test_identical_bytes_in_a_different_encoding_do_not_reuse_a_cached_daily_proof():
    (item,) = daily.parts(HIGH, NINE, NOON)
    args = (NINE, NOON, prior_key(item), item.title, item.excerpt, item.url, item.channel)
    raw = HIGH.encode("utf-16le")
    check = daily_checker()
    assert check(OWNER, raw, *args, encoding="UTF-16le")
    assert not check(OWNER, raw, *args, encoding="UTF-16be")
    assert check(OWNER, HIGH, *args, encoding="UTF-16be")
    assert check(OWNER, HIGH.encode(), *args)


@pytest.mark.parametrize("old_removal", [False, True])
def test_delete_a_legacy_article_before_or_after_distinct_units_are_known(t, old_removal):
    t.now = NINE
    a = deliver(t.folder / "a.md", HIGH)
    b = deliver(t.folder / "b.md", LOW)
    first = grant(t, "grok_file", a)
    assert sync(t, first)["added"] == 1
    high = article(t)
    with writing(t.state.db) as db:
        row = db.get(Article, high["id"])
        row.fingerprint = prior_key(row)
        if old_removal:
            # No spelling can be established from a pre-upgrade deletion.
            db.add(Suppression(owner_id=OWNER, fingerprint=row.fingerprint))
            db.delete(row)
    second = grant(t, "grok_file", b)
    assert sync(t, second)["added"] == 1
    if not old_removal:
        assert len(call(t, "news")["groups"][0]["evidence"]) == 2
        call(t, "news/" + high["id"], "DELETE", **consent(high))
    for path, source in ((a, first), (b, second)):
        os.utime(path, (NINE / 1000,) * 2)
        sync(t, source)
    if old_removal:
        assert not call(t, "news")["total"]
    else:
        assert "5 mW" in article(t)["excerpt"]


def test_same_text_as_the_local_primary_is_not_a_daily_if_the_copy_is_stale(t):
    t.now = NINE
    path = deliver(t.folder / "独立原件.md", B)
    text = path.read_text()
    assert upload(t, "个人.md", text)["action"] == "added"
    source = grant(t, "grok_file", path)
    assert sync(t, source)["duplicates"] == 1
    original = article(t)
    assert "220" in preview(t, original)["materials"][0]["text"]
    assert upload(t, "个人.md", text.replace(B, PERSONAL))["action"] == "updated"
    assert call(t, "news")["total"] == 0
    route = "library/" + original["origin_ids"][0]
    current = call(t, route)
    assert "315" in current["body"]
    call(t, route, "PATCH", body=current["body"], **consent(current))
    assert call(t, "news")["total"] == 0 and not call(t, "home")["daily"]
    assert not call(t, "briefs")["news"]
    with t.state.db() as db:
        assert list(db.scalars(select(Article.id))) == [original["id"]]
