"""Exercise the projection against migrated temporary SQLite databases, never the personal library."""

from collections import Counter
from contextlib import contextmanager
from time import perf_counter

import pytest
from sqlalchemy import event, func, select

from app.core.errors import AppError
from app.models.insights import Article, ArticleOrigin, Bookmark
from app.models.library import Entry, Suppression
from app.repositories.database import database
from app.repositories.owned import writing
from app.services import news
from app.tools import daily

NOW = 1_800_000_000_000


def entry(db, owner="a"):
    report = Entry(owner_id=owner, category="report", title="虚构日报", digest="mock", published_at=NOW)
    db.add(report)
    db.flush()
    return report


def sample(i):
    return daily.Item(
        f"弦音 2.0 样例 {i}",
        f"测试编号 {i} 的可读正文",
        "official",
        f"https://paper.example.org/fixture/{i}",
        {},
        NOW,
        True,
    )


@contextmanager
def count_queries(db):
    conn = db.connection()
    counts = Counter()

    def count(_conn, _cursor, statement, _parameters, _context, _executemany):
        counts[statement.lstrip().split(" ", 1)[0]] += 1

    event.listen(conn, "before_cursor_execute", count)
    try:
        yield counts
    finally:
        event.remove(conn, "before_cursor_execute", count)


def active_count(db, owner):
    return db.scalar(
        select(func.count())
        .select_from(Article)
        .where(Article.owner_id == owner, news.active_article(owner))
    )


@pytest.mark.parametrize("size", [205, 1003])
def test_queries_scale_with_chunks_on_insert_replay_revision_and_restore(tmp_path, monkeypatch, size):
    # Isolate projection cost from parser limits, file access and scheduler latency.
    rows = [sample(i) for i in range(size)]
    monkeypatch.setattr(daily, "parts", lambda body, stamp, now: body)
    with database(tmp_path) as factory, writing(factory) as db:
        report = entry(db)
        chunks = (size + news._CHUNK - 1) // news._CHUNK
        for phase, items in (
            ("new", rows),
            ("repeat", rows),
            ("archive", rows[-5:]),
            ("restore", rows),
        ):
            with count_queries(db) as stats:
                start = perf_counter()
                assert news.reconcile(db, "a", report, items, NOW) == len(items)
                db.flush()
                elapsed_ms = (perf_counter() - start) * 1000
            print(f"{size} {phase} {dict(stats)} {elapsed_ms:.2f} ms")
            # Count SQL executions, not wall time, so slow CI and fast laptops agree.
            assert stats["SELECT"] <= 5 * chunks + 1
            assert sum(stats.values()) <= 8 * chunks + 1
            if phase == "repeat":
                assert not (stats["INSERT"] or stats["UPDATE"] or stats["DELETE"])
            assert active_count(db, "a") == len(items)
            assert db.scalar(select(func.count()).select_from(ArticleOrigin)) == size
        with count_queries(db) as stats:
            news.detach(db, "a", report.id)
        assert stats["SELECT"] <= 3 * chunks + 1
        assert not db.scalar(select(Article.id)) and not db.scalar(select(ArticleOrigin.id))


def test_duplicates_in_same_and_different_chunks_respect_owner_and_suppression(tmp_path, monkeypatch):
    rows = [sample(1), sample(1), sample(2), sample(1), sample(2)]
    monkeypatch.setattr(news, "_CHUNK", 2)
    monkeypatch.setattr(daily, "parts", lambda body, stamp, now: body)
    with database(tmp_path) as factory, writing(factory) as db:
        a, b = entry(db), entry(db, "b")
        assert news.reconcile(db, "a", a, rows, NOW) == 2
        article = db.scalar(select(Article).where(Article.title == sample(1).title))
        db.add(Suppression(owner_id="b", fingerprint=article.fingerprint))
        assert news.reconcile(db, "b", b, rows, NOW) == 1
        assert active_count(db, "b") == 1 and active_count(db, "a") == 2
        with pytest.raises(AppError) as exc:
            news.reconcile(db, "b", a, rows, NOW)
        assert exc.value.status == 404
        news.detach(db, "b", a.id)
        assert active_count(db, "a") == 2 and active_count(db, "b") == 1
        assert db.scalar(select(func.count()).select_from(ArticleOrigin)) == 3


def test_revision_retains_other_sources_bookmarks_and_human_review(tmp_path):
    body = "【独立评测】弦音 2.0｜虚构实验图表｜https://paper.example.org/fixture"
    revised = "【官方发布】弦音 2.1｜虚构模型更新｜https://paper.example.org/update"
    with database(tmp_path) as factory, writing(factory) as db:
        a, b = entry(db), entry(db)
        assert news.reconcile(db, "a", a, body, NOW) == 1
        article = db.scalar(select(Article))
        article.reviewed = True
        article.facts = {"task": "本人核对的样例"}
        article.version += 1
        db.add(Bookmark(owner_id="a", article_id=article.id, target=article.id))
        assert news.reconcile(db, "a", b, body, NOW + 1) == 1
        news.reconcile(db, "a", a, revised, NOW + 2)
        assert article.version == 2 and article.updated_at == NOW
        assert news.evidence(article, db=db).origin_ids == [b.id]
        news.reconcile(db, "a", b, revised, NOW + 3)
        assert article.version == 3 and news.evidence(article, db=db).archived
        news.reconcile(db, "a", b, revised, NOW + 4)
        assert article.version == 3 and db.scalar(select(Bookmark.id))
        news.reconcile(db, "a", a, body, NOW + 5)
        assert article.updated_at == NOW + 5 and article.version == 3
        assert article.reviewed and article.facts == {"task": "本人核对的样例"}
        assert news.evidence(article, db=db).origin_ids == [a.id]
        news.detach(db, "a", a.id)
        assert db.scalar(select(Bookmark.id)) and news.evidence(article, db=db).archived
        news.detach(db, "a", b.id)
        assert not db.scalar(select(Article.id)) and not db.scalar(select(Bookmark.id))


def test_interrupted_second_chunk_rolls_back_first_chunk(tmp_path, monkeypatch):
    monkeypatch.setattr(news, "_CHUNK", 2)
    monkeypatch.setattr(daily, "parts", lambda body, stamp, now: body)
    with database(tmp_path) as factory:
        with writing(factory) as db:
            report = entry(db)
            news.reconcile(db, "a", report, [sample(0)], NOW)

        def interrupted():
            yield sample(1)
            yield sample(2)
            raise RuntimeError("interrupted")

        with pytest.raises(RuntimeError, match="interrupted"), writing(factory) as db:
            news.reconcile(db, "a", report, interrupted(), NOW + 1)
        with factory() as db:
            assert list(db.scalars(select(Article.title))) == [sample(0).title]
            assert active_count(db, "a") == 1
            assert db.scalar(select(func.count()).select_from(ArticleOrigin)) == 1
