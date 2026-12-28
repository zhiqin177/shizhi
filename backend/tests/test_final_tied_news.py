"""Same-second news. Repeated read-only projections inside one unmodified database."""

import json
from hashlib import sha256

from sqlalchemy import event, select
from test_final_device_policy import NOW, A, desktop, populate
from test_final_news_original import receive

from app.core.config import OWNER
from app.models.briefs import Phone
from app.models.insights import Article
from app.schemas.briefs import Command
from app.schemas.reading_feed import Listing, Open
from app.services import phones, reading_feed

COUNT = 29
PREFIX = "北岸同秒虚构公告"
BODY = "# 同秒资讯复查\n\n" + "\n\n".join(
    f"{i}. **{PREFIX}{i:02d}**\n   - 发布时间：2026-12-27 16:19\n"
    f"   - 编号{i:02d}的公开记录单独校对。\n   - 该条的段尾是第{i:02d}号。"
    for i in range(1, COUNT + 1)
)


def read_only(t, *, neighbors=False):
    commands = []
    engine = t.state.db.kw["bind"]

    def monitor(conn, cursor, sql, *args):
        if sql.lstrip().lower().startswith(("insert", "update", "delete", "replace")):
            commands.append(sql.split()[0])

    event.listen(engine, "before_cursor_execute", monitor)
    try:
        with phones.snapshot(t.state.db) as db:
            phone = db.get(Phone, A)
            articles = list(
                db.scalars(
                    select(Article)
                    .where(Article.owner_id == OWNER, Article.title.startswith(PREFIX))
                    .order_by(Article.id)
                )
            )
            assert len(articles) == COUNT and len({a.published_at for a in articles}) == 1
            ids = {a.title: a.id for a in articles}
            assert len(ids) == COUNT and len(set(ids.values())) == COUNT
            published = sorted(ids)
            result = {}
            for op in ("news", "feed", "read"):
                pages = []
                offered = []
                data = {}
                for _ in range(6):
                    wire, _ = phones._authorized_payload(db, phone, Command(operation=op, **data), NOW)
                    pages.append(wire)
                    page = json.loads(wire)
                    if op == "read":
                        group = page["news"]
                        assert page["news_offset"] == len(offered) and page["news_total"] == COUNT + 1
                        offered.extend(group)
                        if len(offered) == page["news_total"]:
                            break
                        data = {"news_offset": len(offered)}
                    else:
                        offered.extend(slot["story"] for slot in page["items"])
                        if op == "news":
                            for slot in page["items"]:
                                name = slot["story"]["title"]
                                if name in ids:
                                    assert slot["original"]["state"] == "available"
                                    assert slot["original"]["text"].endswith(
                                        "\n该条的段尾是第" + name[-2:] + "号。"
                                    )
                        after = page["next_page"]
                        if after is None:
                            break
                        data = {k: v for k, v in after.items() if v is not None}
                        assert data["news_offset"] == len(offered)
                assert len(pages) == 3
                order = [a["title"] for a in offered if a["title"] in ids]
                assert len(offered) == COUNT + 1 and sorted(order) == published
                assert order == list(ids)
                result[op] = pages
            desktop_pages = []
            rows = []
            cursor = None
            for _ in range(9):
                options = Listing(daily_only=True, limit=7, cursor=cursor)
                page = reading_feed.page(db, OWNER, options, NOW)
                desktop_pages.append(page.model_dump_json().encode())
                rows.extend(page.items)
                cursor = page.next_cursor
                if not cursor:
                    break
            assert len(desktop_pages) == 5 and len(rows) == COUNT + 1
            seen = [row.title for row in rows if row.title in ids]
            assert sorted(seen) == published and seen == list(ids)  # must match authorized public pages
            assert len({row.key for row in rows}) == len(rows)
            if neighbors:
                # Resume exactly at a page boundary. Prior snapshots still
                # traverse the original descending tie order, never the new one.
                old_id = sha256(f"feed.v1.daily\0{OWNER}\0all\0None\0None\0".encode()).hexdigest()[:24]
                old_snapshot = page.snapshot.rsplit(".", 1)[0] + "." + old_id
                old = reading_feed.page(
                    db, OWNER, Listing(daily_only=True, snapshot=old_snapshot, limit=50), NOW
                )
                assert [x.title for x in old.items if x.title in ids] == list(reversed(ids))
                previous = reading_feed.page(
                    db, OWNER, Listing(daily_only=True, snapshot=old_snapshot, limit=7), NOW
                )
                tail = reading_feed.page(
                    db, OWNER, Listing(daily_only=True, cursor=previous.next_cursor, limit=50), NOW
                )
                assert previous.items + tail.items == old.items
                boundary = old.items[7]
                resumed = reading_feed.page(
                    db,
                    OWNER,
                    Listing(daily_only=True, snapshot=old_snapshot, anchor=boundary.key, limit=50),
                    NOW,
                )
                assert resumed.snapshot == old_snapshot and resumed.items == old.items[7:]
                for i in (0, 6, 7, len(old.items) - 1):
                    item = old.items[i]
                    prior = reading_feed.detail(
                        db,
                        OWNER,
                        Open(
                            daily_only=True,
                            snapshot=old_snapshot,
                            key=item.key,
                            anchor=boundary.key,
                            version=item.version,
                        ),
                        NOW,
                    )
                    assert prior.snapshot == old_snapshot and prior.return_key == boundary.key
                    assert prior.item == item
                    assert (prior.previous.key if prior.previous else None) == (
                        old.items[i - 1].key if i else None
                    )
                    assert (prior.next.key if prior.next else None) == (
                        old.items[i + 1].key if i + 1 < len(old.items) else None
                    )
                at = reading_feed.page(
                    db,
                    OWNER,
                    Listing(daily_only=True, snapshot=page.snapshot, anchor=rows[7].key, limit=50),
                    NOW,
                )
                assert at.items == rows[7:]
                for i, row in enumerate(rows):
                    info = reading_feed.detail(
                        db,
                        OWNER,
                        Open(
                            daily_only=True,
                            snapshot=page.snapshot,
                            key=row.key,
                            anchor=rows[0].key,
                            version=row.version,
                        ),
                        NOW,
                    )
                    assert info.return_key == rows[0].key
                    assert (info.previous.key if info.previous else None) == (
                        rows[i - 1].key if i else None
                    )
                    assert (info.next.key if info.next else None) == (
                        rows[i + 1].key if i + 1 < len(rows) else None
                    )
            result["desktop"] = desktop_pages
            return ids, result
    finally:
        event.remove(engine, "before_cursor_execute", monitor)
        assert not commands


def test_unchanged_same_second_including_resume_rebuild_and_export(tmp_path):
    first = None
    for copy in (1, 2):
        home = tmp_path / str(copy)
        home.mkdir()
        with desktop(home) as t:
            populate(t)
            receive(t, BODY, ref="tied")
            identities, expected = read_only(t, neighbors=True)
            for _ in range(2):
                assert read_only(t) == (identities, expected)
        with desktop(home) as reopened:
            assert read_only(reopened) == (identities, expected)
        if first is not None:
            assert first.keys() == identities.keys()
            assert all(first[title] != identities[title] for title in identities)
        print(
            json.dumps(
                {
                    "db": copy,
                    "tie": COUNT,
                    "same_database_reads": 4,
                    "reopened": True,
                    "navigation": COUNT + 1,
                    "order_changed_after_new_ids": None
                    if first is None
                    else list(first) != list(identities),
                    "identical_exports": {
                        k: [len(v), sha256(b"".join(v)).hexdigest()] for k, v in expected.items()
                    },
                }
            )
        )
        first = identities
