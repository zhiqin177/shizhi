"""Display precision on fictional entries, public releases and approved summaries."""

from datetime import date, datetime

import pytest
from library_support import call, project, upload
from test_phone_continuity import endpoints, project_clock
from test_phone_scope import configure, pair_phone
from test_phone_summary_preview import confirm, draft, preview
from test_reading_devices import send
from test_reading_feed import detail, page
from test_topic_frontier import seed

from app.core.config import OWNER
from app.schemas.insights import PressItem
from app.services import phone_feed
from app.services.research import SHANGHAI


def stamp(value):
    return int(datetime.fromisoformat(value).replace(tzinfo=SHANGHAI).timestamp() * 1000)


def test_desktop_feed_detail_and_history_do_not_invent_release_times(user):
    seed(
        user.state.db,
        [
            "【官方发布】轻舟 2.0｜试用版提供搜索。｜2025-12-30｜https://release.example/date",
            "【官方发布】轻舟 2.1｜试用版增加目录。｜https://release.example/daily",
        ],
        OWNER,
        stamp("2026-01-01T08:32"),
    )
    rows = page(user)["items"]
    assert len(rows) == 2
    for row in rows:
        assert detail(user, row["key"])["item"] == row
        assert not row["stated_time"]
        info = row["time_info"]
        if row["day"] == "2025-12-30":
            assert row["stated_date"]
            assert info["basis"] == "original" and info["precision"] == "day"
            assert info["datetime"] == "2025-12-30" and "00:00" not in info["label"]
        else:
            assert not row["stated_date"]
            assert info["basis"] == "daily" and info["precision"] == "minute"
            assert info["datetime"] == "2026-01-01T08:32+08:00" and "日报" in info["label"]
    entry = upload(user, "周报.md", "按分区展示城市天气。")["entry"]
    story = detail(user, "entry:" + entry["id"])["item"]
    info = story["time_info"]
    assert not story["stated_date"] and not story["stated_time"]
    assert info["basis"] == "record" and "本机" in info["label"]
    visit = call(
        user,
        "reading/history",
        "PUT",
        key=story["key"],
        source_version=story["version"],
        visit_version=0,
        confirm=True,
    )
    assert visit["item"]["time_info"] == info


@pytest.mark.parametrize("state", ["corrected", "withdrawn", "available"])
def test_missing_time_never_uses_today_or_epoch(state):
    row = phone_feed._card(PressItem(state=state), True)
    assert row.day is None and row.time_info.datetime is None
    assert row.time_info.basis == row.time_info.precision == "unknown"
    assert row.time_info.label == "时间未注明"


@pytest.mark.parametrize("state", ["corrected", "withdrawn"])
def test_removed_card_does_not_restore_any_date(state):
    row = phone_feed._card(
        PressItem(state=state, published_at=stamp("2026-12-31T23:59"), stated_date=True), True
    )
    assert row.day is None and row.time_info.datetime is None


def test_phone_release_day_and_cross_year_label():
    today = date(2027, 1, 1)
    release = PressItem(state="available", published_at=stamp("2026-12-31T00:00"), stated_date=True)
    item = phone_feed._card(release, True, today)
    assert item.time_info.datetime == item.day == "2026-12-31"
    assert "2026 年 12 月 31 日" in item.time_info.label and "00:00" not in item.time_info.label
    report = PressItem(state="available", published_at=stamp("2027-01-01T08:09"))
    info = phone_feed._card(report, True, today).time_info
    assert info.basis == "daily" and "1 月 1 日 08:09" in info.label and "年" not in info.label


def test_phone_summary_uses_only_approval_clock(paths, monkeypatch):
    moment = project_clock(monkeypatch)
    with endpoints(paths, moment, monkeypatch) as t:
        peer, route = pair_phone(t)
        options = configure(t, route, call(t, route))
        e = upload(t, "南坡.md", "南坡的竹林里有九只水鸟。")["entry"]
        p = project(t, "山谷观察", next_step="周末统计北坡")
        assert not send(t, peer, "feed")["items"]
        moment.now = stamp("2026-12-31T23:58")
        d = draft(options, e, "四个分组已经重新查验。", "research")
        p_opt = confirm(t, route, d, preview(t, route, d))
        moment.now = stamp("2027-01-01T00:00")
        d = draft(p_opt, p, "按周整理观察报告。")
        confirm(t, route, d, preview(t, route, d))
        rows = send(t, peer, "feed")["items"]
        assert len(rows) == 2
        assert all(
            r["time_info"]["basis"] == "confirmed" and "确认" in r["time_info"]["label"] for r in rows
        )
        assert all(r["story"]["received_at"] is None for r in rows)
        assert [r["time_info"]["datetime"] for r in rows] == [
            "2027-01-01T00:00+08:00",
            "2026-12-31T23:58+08:00",
        ]
        assert "山谷观察" not in str(rows) and "竹林" not in str(rows)


@pytest.mark.parametrize(
    "when,iso,precision",
    [
        ("2026-12-30", "2026-12-30", "day"),
        ("2026-12-30 00:00", "2026-12-30T00:00+08:00", "minute"),
        ("2026-12-29T16:00Z", "2026-12-30T00:00+08:00", "minute"),
        ("2026-12-31T00:27:14+09:00", "2026-12-30T23:27+08:00", "minute"),
    ],
)
def test_source_to_pair_and_desktop_preserves_precision(paths, monkeypatch, when, iso, precision):
    moment = project_clock(monkeypatch)
    with endpoints(paths, moment, monkeypatch) as t:
        peer, _ = pair_phone(t)
        seed(
            t.state.db,
            [f"【官方发布】白浪 2.1｜增加一键标注。｜{when}｜https://release.example/note"],
            OWNER,
            stamp("2026-12-31T08:48"),
        )
        moment.now = stamp("2026-12-31T12:00")
        t.state.scheduler.publish()
        [desktop] = page(t)["items"]
        evidence = detail(t, desktop["key"])["article_evidence"]
        [mobile] = send(t, peer, "feed")["items"]
        assert desktop["time_info"] == mobile["time_info"]
        expected = precision == "minute"
        for part in [desktop, mobile["story"], evidence]:
            assert part["stated_date"] and part["stated_time"] is expected
        assert mobile["story"]["received_at"] is None and "received_at" not in mobile["time_info"]
        info = mobile["time_info"]
        assert info["precision"] == precision and info["basis"] == "original"
        assert info["datetime"] == iso and mobile["day"] == desktop["day"] == "2026-12-30"
        assert (":" in info["label"]) is expected
        if expected:
            assert iso[11:16] in info["label"]
        assert not t.state.accounts.calls


def test_undated_digest_midnight_has_no_asserted_clock():
    info = phone_feed._card(
        PressItem(state="available", published_at=stamp("2026-01-01T00:00")), True
    ).time_info
    assert info.precision == "day" and info.basis == "daily" and "00:00" not in info.label
