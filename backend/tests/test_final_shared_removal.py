"""Collision over an old fragment key. The application may not infer its group."""

import sqlite3

import pytest
from library_support import call
from sqlalchemy import select
from test_final_news_original import receive
from test_reading_feed import page

from app.core.config import OWNER
from app.models.insights import Article, Bookmark
from app.models.library import Edition, Entry, Source, Suppression, now_ms
from app.repositories.owned import writing
from app.services import library
from app.services.daily_evidence import legacy_key
from app.tools import daily

A = "东山图书馆开放第一批音频"
B = "西山图书馆推出讲座逐字稿"
C = "北山馆下周开放目录"
SHARED = "每周三在服务台申请试读。"
DISTINCT = "每周四在服务台申请试读。"


@pytest.mark.parametrize("legacy", [True, False])
@pytest.mark.parametrize("repeat", [True, False])
def test_shared_child_is_suppressed_only_for_exactly_affected_groups(
    user, monkeypatch, tmp_path, legacy, repeat
):
    text = (
        f"# 虚构晚间消息\n\n1. **{A}**\n   - 东馆提供短录音试听。\n   - {SHARED}\n\n"
        f"2. **{B}**\n   - 西馆仅提供讲座文字。\n   - {SHARED if repeat else DISTINCT}\n\n"
        f"3. **{C}**\n   - 北馆本次仅供在线检索。"
    )
    with monkeypatch.context() as flat:
        flat.setattr(daily, "grouped_topics", lambda *args, **kwargs: [])
        eid, version = receive(user, text, legacy=legacy)
        with writing(user.state.db) as db:
            entry = db.get(Entry, eid)
            stamp = entry.published_at
            old = db.scalars(select(Article).where(Article.title == SHARED)).one()
            article = db.scalars(select(Article).where(Article.title == A)).one()
            saved_key = article.id
            db.add(Bookmark(owner_id=OWNER, article_id=saved_key, target="article:" + saved_key))
            key, old_version = old.id, old.version
            if legacy:
                db.add(Suppression(owner_id=OWNER, fingerprint=legacy_key(old)))
                db.delete(old)
        if not legacy:
            call(user, "news/" + key, "DELETE", version=old_version, confirm=True)
    with user.state.db() as db:
        before = db.scalars(select(Suppression.fingerprint)).one()
        mark = db.scalar(select(Bookmark)).id
        revision = db.scalars(select(Edition.id)).one()
        dbpath = db.get_bind().url.database
    backup = tmp_path / "copy-before.db"
    assert str(backup) != dbpath
    with sqlite3.connect(f"file:{dbpath}?mode=ro", uri=True) as src, sqlite3.connect(backup) as dest:
        src.backup(dest)
    for _ in range(2):
        with writing(user.state.db) as db:
            source = db.scalars(select(Source)).one()
            report = daily.Report("first", "虚构资讯简报", text, stamp)
            assert library.put_daily(db, OWNER, source, report, now_ms()) == "duplicates"
        cards = page(user, daily_only=True)["items"]
        assert {c["title"] for c in cards} == ({C} if repeat else {B, C})
        assert len(cards) == (1 if repeat else 2)
        assert SHARED not in str(cards)
        with user.state.db() as db:
            entry = db.scalars(select(Entry)).one()
            assert (entry.id, entry.version, entry.body) == (eid, version, text)
            assert db.scalars(select(Edition.id)).one() == revision
            assert db.scalars(select(Suppression.fingerprint)).one() == before
            saved = db.scalars(select(Bookmark)).one()
            assert (saved.id, saved.article_id) == (mark, saved_key)
    with sqlite3.connect(f"file:{backup}?mode=ro", uri=True) as copy:
        assert copy.execute("pragma integrity_check").fetchone() == ("ok",)
        for model, columns, expected in (
            (Entry, "id, version, body", (eid, version, text)),
            (Edition, "id", (revision,)),
            (Bookmark, "id, article_id", (mark, saved_key)),
            (Suppression, "fingerprint", (before,)),
        ):
            assert copy.execute(f"select {columns} from {model.__tablename__}").fetchall() == [expected]
