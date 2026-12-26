"""Cached daily evidence is only a shortcut within the current read."""

import sqlite3
from contextlib import closing

import pytest
from sqlalchemy import func, select
from test_daily_anchor_evidence import NEGATIVE, POSITIVE, YES
from test_grok_daily import NINE

from app.models.insights import Article, ArticleOrigin
from app.models.library import Entry, Source
from app.repositories import database as store
from app.repositories.owned import writing
from app.services import library, news
from app.tools import daily


def insert(db, owner, body):
    src = Source(owner_id=owner, kind="grok_file", identity="s", label="临时日报")
    db.add(src)
    db.flush()
    report = daily.Report("r", "稿件", body, NINE)
    assert library.put_daily(db, owner, src, report, NINE) == "added"
    return db.scalar(select(Entry).where(Entry.owner_id == owner))


def count(owner):
    return (
        select(func.count())
        .select_from(Article)
        .where(Article.owner_id == owner, news.active_article(owner))
    )


@pytest.mark.parametrize("encoding", ["UTF-8", "UTF-16le", "UTF-16be"])
def test_same_compiled_query_rechecks_the_actual_delivery_each_time(tmp_path, encoding):
    with closing(sqlite3.connect(tmp_path / "shizhi.sqlite3")) as conn:
        conn.execute("PRAGMA encoding='" + encoding + "'")
        conn.execute("CREATE TABLE example(value TEXT)")
    with store.database(tmp_path) as factory, writing(factory) as db:
        first = insert(db, "a", POSITIVE)
        second = insert(db, "b", NEGATIVE)
        check = count("a")
        assert db.scalar(check) == db.scalar(check) == 1
        stored = first.digest, first.version
        # Simulate an older extractor's positive projection over an original
        # whose negation was lost. Deliberately leave the stored metadata alone.
        first.body = NEGATIVE
        assert db.scalar(check) == 0
        assert (first.digest, first.version) == stored
        assert db.scalar(count("b")) == 1
        assert second.body == first.body
        first.body = POSITIVE
        assert db.scalar(check) == 1
        row = db.scalar(select(Article).where(Article.owner_id == "a"))
        assert row.excerpt == YES and news.supports_excerpt(db, "a", row)
        first.body = NEGATIVE
        assert not news.supports_excerpt(db, "a", row)
        assert db.scalar(check) == 0


@pytest.mark.parametrize("line", [POSITIVE, NEGATIVE])
def test_large_input_reaches_checker_once_per_contiguous_receipt_and_execution(
    tmp_path, monkeypatch, line
):
    inputs = []
    original = store.daily_reader

    def measure(*args):
        checker = original(*args)

        def tracked(*values):
            if isinstance(values[-1], bytes):
                inputs.append(len(values[-1]))
            return checker(*values)

        return tracked

    monkeypatch.setattr(store, "daily_reader", measure)
    text = "\n".join(line.replace("/one", "/one" + str(i)) for i in range(220))
    with store.database(tmp_path) as factory, writing(factory) as db:
        insert(db, "a", text)
        size = len(text.encode())
        inputs.clear()
        query = count("a")
        for _ in range(2):
            assert db.scalar(query) == 220
        assert inputs == [size, size]
        early = db.scalar(select(ArticleOrigin).limit(1))
        early.created_at += 1
        assert db.scalar(query) == 220
        assert 2 <= len(inputs) - 2 <= 3
