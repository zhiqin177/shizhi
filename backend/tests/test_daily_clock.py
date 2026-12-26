"""New feed timestamps must preserve exact excerpts, older removals and cross-year dates."""

import pytest
from sqlalchemy import select
from test_news_chunks import entry

from app.models.insights import Article
from app.models.library import Suppression
from app.repositories.database import database
from app.repositories.owned import writing
from app.services import news
from app.services.daily_evidence import daily_checker, legacy_key
from app.tools import daily
from app.tools.documents import ReadIssue

NOW = daily.clock_stamp("2027-01-01 08:52")
STORY = "- 【官方发布】松湖 1.2 发布｜新增图文切换。｜{}｜https://release.example/clock"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2026-12-31 13:45", "2026-12-31 13:45"),
        ("发布时间：2026-12-31T16:08Z", "2027-01-01 00:08"),
        ("2026-12-31T23:54:00+09:00", "2026-12-31 22:54"),
        ("发布日期：2027-01-01 00:00", "2027-01-01 00:00"),
    ],
)
def test_exact_time_only_in_a_whole_field(value, expected):
    raw = STORY.format(value)
    (item,) = daily.parts(raw, NOW, NOW)
    assert item.stated_date and item.stated_time and item.published_at == daily.clock_stamp(expected)
    assert item.excerpt == "新增图文切换。"
    proof = daily_checker()
    for version in [item, item.prior_time]:
        assert proof(
            "a",
            raw,
            NOW,
            NOW,
            news.story_key(version),
            version.title,
            version.excerpt,
            version.url,
            version.channel,
        )
    assert not proof(
        "a",
        STORY.format("2026-10-01 09:11"),
        NOW,
        NOW,
        news.story_key(item),
        item.title,
        item.excerpt,
        item.url,
        item.channel,
    )


@pytest.mark.parametrize(
    "value",
    [
        "2026-12-31",
        "将于 2026-12-31 13:45 发布",
        "2027-02-01 06:57",
        "2026-02-30 05:10",
        "2026-12-31 23:61",
        "2026-11-22 12:20｜2026-11-22 12:22",
        "2026-11-22T12:20+04:61",
        "2026-12-31 08:21｜2026-12-31",
    ],
)
def test_no_lost_precision_is_invented(value):
    (item,) = daily.parts(STORY.format(value), NOW, NOW)
    assert not item.stated_time
    if value == "2026-12-31":
        assert item.stated_date
        (midnight,) = daily.parts(STORY.format(value + " 00:00"), NOW, NOW)
        assert midnight.published_at == item.published_at and midnight.stated_time
        assert news.story_key(item) != news.story_key(midnight)


def test_time_in_structured_delivery():
    line = dict(title="松湖二期", summary="试点增加两个入口。", published_at="2026-12-31T13:45")
    report = daily.structured({"items": [line]}, NOW, "one")
    (item,) = daily.parts(report.text, NOW, NOW)
    assert item.stated_time and item.published_at == daily.clock_stamp("2026-12-31 13:45")
    with pytest.raises(ReadIssue):
        daily.structured({"items": [dict(line, published_at="2026-12-31T28:13")]}, NOW, "two")


@pytest.mark.parametrize("old_key", [legacy_key, news.story_key])
def test_old_removal_is_not_reimported_under_a_new_clock(tmp_path, old_key):
    raw = STORY.format("2026-12-31 13:45")
    (item,) = daily.parts(raw, NOW, NOW)
    with database(tmp_path) as factory, writing(factory) as db:
        row = entry(db)
        db.add(Suppression(owner_id="a", fingerprint=old_key(item.prior_time)))
        db.flush()
        assert news.reconcile(db, "a", row, raw, NOW) == 0
        assert db.scalar(select(Article.id)) is None
