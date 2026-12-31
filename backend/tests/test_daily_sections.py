"""Counted daily sections, dashboard furniture and historical projections. All synthetic."""

from hashlib import sha256

import pytest
from library_support import call
from sqlalchemy import func, select
from test_final_news_original import receive
from test_grok_daily import NINE
from test_reading_feed import dates, detail, page

from app.core.config import OWNER
from app.models.insights import Article, ArticleOrigin, Bookmark
from app.models.library import Entry, now_ms
from app.repositories.owned import writing
from app.services import news, press
from app.services.daily_evidence import daily_index, daily_reader
from app.tools import daily

OVERVIEW = """虚构产品日报

本期共整理 30 条资讯，分批发送。

### 总览
- 覆盖时间：昨天九点到今天九点。
- 栏目篇数统计：第一部分有十一条。
- 今日线索整理说明：以虚构的录音场景为主。
- 报告入口：https://paper.example/issue

"""
HEADING = "### 一、语音实测（11 条，先发前 6 条）"
TITLES = [f"虚构工具{i}支持按句定位录音" for i in range(1, 7)]
LONG = "在相同环境中比较音频片段。" * 35
STORIES = [
    f"【{label}】{title}｜场景：小组录音｜{LONG}｜第{i}号独有尾段。｜https://test.example/{i}"
    for i, (title, label) in enumerate(
        zip(TITLES, ["个人反馈", "独立评测", "产品实践"] * 2, strict=True), 1
    )
]
BODY = OVERVIEW + HEADING + "\n" + "\n".join(STORIES)
SCOPE = dict(daily_only=True, section="all")


def test_split_daily_is_six_cards_not_count_or_summary(user):
    eid, version = receive(user, BODY)
    rows = page(user, **SCOPE)["items"]
    assert len(rows) == 6
    assert [row["title"] for row in rows] == TITLES
    for i, row in enumerate(rows, 1):
        proof = row["daily_original"]
        assert proof["state"] == "available"
        assert proof["text"] == f"场景：小组录音\n{LONG}\n第{i}号独有尾段。"
        assert proof["url"] == f"https://test.example/{i}"
        assert proof["report"] == dict(
            id=eid, version=version, title="虚构资讯简报", position=i, sectioned=True
        )
    assert sum(d["count"] for d in dates(user, **SCOPE)["days"]) == 6
    assert not page(user, **SCOPE, q="覆盖时间")["items"]
    assert not page(user, **SCOPE, q="先发前")["items"]
    assert page(user, **SCOPE, q="第6号独有尾段")["items"] == [rows[-1]]
    assert [r["title"] for r in page(user, daily_only=True, section="product")["items"]] == TITLES[2::3]
    assert call(user, "library/" + eid)["body"] == BODY
    with user.state.db() as db:
        assert list(db.scalars(press.articles(OWNER, 0, now_ms() + 1, None))) == [
            row["id"] for row in rows
        ]
    assert not user.accounts.calls and not user.calls


def test_section_cursor_anchor_and_neighbors(user, monkeypatch):
    values = iter(f"{n:032x}" for n in range(80, 0, -1))
    monkeypatch.setattr(news, "uid", lambda: next(values))
    receive(user, BODY)
    start = page(user, **SCOPE, limit=2)
    rows = list(start["items"])
    cursor = start["next_cursor"]
    for _ in range(2):
        part = page(user, **SCOPE, cursor=cursor, limit=2)
        rows.extend(part["items"])
        cursor = part["next_cursor"]
    assert cursor is None
    assert [r["title"] for r in rows] == TITLES
    scope = dict(**SCOPE, snapshot=start["snapshot"])
    assert page(user, **scope, anchor=rows[2]["key"])["items"] == rows[2:]
    for i, row in enumerate(rows):
        opened = detail(user, row["key"], **scope)
        assert opened["item"] == row
        assert (opened["previous"] or {}).get("key") == (rows[i - 1]["key"] if i else None)
        assert (opened["next"] or {}).get("key") == (rows[i + 1]["key"] if i < 5 else None)
    old = sha256(f"feed.v1.daily.press.v2\0{OWNER}\0all\0None\0None\0".encode()).hexdigest()[:24]
    previous = start["snapshot"].rsplit(".", 1)[0] + "." + old
    first = page(user, **SCOPE, snapshot=previous, limit=3)
    last = page(user, **SCOPE, cursor=first["next_cursor"])
    assert [row["key"] for row in first["items"] + last["items"]] == sorted(r["key"] for r in rows)


@pytest.mark.parametrize(
    "overview,stored",
    [
        (OVERVIEW, 12),
        (OVERVIEW.replace("本期共整理 30 条资讯，分批发送。", "今日资讯汇总，分批发送。"), 11),
    ],
)
def test_historical_dashboard_projections_are_not_reimported_or_deleted(
    user, monkeypatch, overview, stored
):
    body = BODY.replace(OVERVIEW, overview)
    # The old parser split all four bullets plus the heading into five extra projections.
    with monkeypatch.context() as patch:
        patch.setattr(daily, "section_lines", lambda lines: None)
        eid, _ = receive(user, body)
    with writing(user.state.db) as db:
        rows = {row.title: row.id for row in db.scalars(select(Article))}
        assert len(rows) == stored
        banner = rows[HEADING[4:]]
        db.add(
            Bookmark(owner_id=OWNER, target="article:" + rows[TITLES[1]], article_id=rows[TITLES[1]])
        )
    seen = page(user, **SCOPE)["items"]
    assert [r["id"] for r in seen] == [rows[t] for t in TITLES]
    assert seen[1]["favorite"]
    assert len(page(user, **SCOPE, favorites_only=True)["items"]) == 1
    assert not page(user, **SCOPE, q="覆盖时间")["items"]
    detail(user, "article:" + banner, 404, **SCOPE)
    with user.state.db() as db:
        assert db.get(Entry, eid).body == body
        assert db.scalar(select(func.count()).select_from(Article)) == stored
        assert db.scalar(select(func.count()).select_from(ArticleOrigin)) == stored
        assert db.scalar(select(Bookmark.article_id)) == rows[TITLES[1]]
        assert (
            db.scalar(select(func.count()).select_from(Article).where(news.active_article(OWNER))) == 6
        )


@pytest.mark.parametrize("encoding", ["UTF-8", "UTF-16le", "UTF-16be"])
def test_legacy_plain_fast_path_cannot_certify_section_heading(encoding):
    read = daily_reader(daily_index(), encoding)
    (heading,) = daily.parts(HEADING, NINE, NINE)
    params = (
        1,
        "entry",
        OWNER,
        NINE,
        NINE,
        news.story_key(heading),
        heading.title,
        heading.excerpt,
        heading.url,
        heading.channel,
    )
    assert read(*params, BODY.encode(encoding)) is False


def test_only_suppress_clear_structure_never_fill_a_count_or_drop_real_missing_story():
    split = (
        HEADING
        + "\n"
        + STORIES[0]
        + "\n## 二、使用体验（3条）\n"
        + STORIES[1]
        + "\n【资讯】另一个只有标题的真实条目"
    )
    assert [x.title for x in daily.parts(split, NINE, NINE)] == TITLES[:2] + [
        "另一个只有标题的真实条目"
    ]
    assert [x.title for x in daily.parts("### 新规公布（11 条）\n仍有单独正文。", NINE, NINE)] == [
        "新规公布（11 条）"
    ]
    stand_alone = "### 总览\n- 一项独立发布值得了解\n- 另一项独立发布值得了解"
    assert len(daily.parts(stand_alone, NINE, NINE)) == 2
    unrelated = "### 总览\n- 云船发布：新设备支持离线播放\n" + HEADING + "\n" + STORIES[0]
    assert daily.parts(unrelated, NINE, NINE)[0].title == "云船发布：新设备支持离线播放"
    earlier = "【资讯】上一条独立发布｜这篇有原文。\n"
    assert daily.parts(earlier + BODY, NINE, NINE)[0].title == "上一条独立发布"
