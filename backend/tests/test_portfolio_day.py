from datetime import datetime

import pytest
import test_portfolio as fake
from test_workspace_consistency import edit, open_app, request, setup

from app.services import portfolio
from app.tools import orca_catalog


def moment(stamp):
    return int(datetime.fromisoformat(stamp).replace(tzinfo=portfolio.LOCAL).timestamp() * 1000)


def clock(monkeypatch, at):
    time = [moment(at)]
    for obj in (fake, orca_catalog, portfolio):
        monkeypatch.setattr(obj, "now_ms", lambda: time[0])
    return time


@pytest.mark.parametrize(
    "start,end,crossed",
    [
        ("2026-12-31 23:58", "2027-01-01 00:02", True),
        ("2026-11-30 23:58", "2026-12-01 00:02", True),
        ("2026-12-31 07:58", "2026-12-31 08:02", False),
        ("2026-12-31 19:58", "2026-12-31 20:02", False),
    ],
)
def test_activity_day_depends_on_shanghai_not_revision(tmp_path, monkeypatch, start, end, crossed):
    tm = clock(monkeypatch, start)
    root, product, listing = setup(tmp_path, monkeypatch)

    def ask(c, question):
        return request(c, "portfolio/ask", question=question, area=None, revision=v["revision"])

    with open_app(root, product, listing) as c:
        v = edit(c, {"revision": 0}, "update")
        assert len(v["suggested"]) == 5
        first = ask(c, "今天有更新吗？")
        assert "活动不代表" in first["answer"] and start in first["evidence"]
        assert "上海日期 " + start[:10] in first["evidence"]
        assert ask(c, "今日活动") == first
        ordinary = [ask(c, q) for q in ("在做哪些？", "叶片的版本？", "哪些已完成？")]
        tm[0] = moment(end)
        second = ask(c, "今天有更新吗？")
        assert "上海日期 " + end[:10] in second["evidence"]
        assert start in second["evidence"]
        if crossed:
            assert "无法确认" in second["answer"] and "叶片" not in second["answer"]
        else:
            assert first == second
        assert ordinary == [ask(c, q) for q in ("在做哪些？", "叶片的版本？", "哪些已完成？")]
        latest = request(c, "portfolio")
        assert latest == {**v, "suggested": [] if crossed else v["suggested"]}
    with open_app(root, product, listing) as c:
        assert ask(c, "今天有更新吗？") == second and request(c, "portfolio") == latest
        assert listing.calls == 1 and product.calls == 0
        for row in listing.data[2]["records"]:
            row["lastActivityAt"] = tm[0]
        v = edit(c, v, "update")
        assert len(v["suggested"]) == 5
        refreshed = ask(c, "今天有更新吗？")
        assert end in refreshed["evidence"] and "活动不代表" in refreshed["answer"]


def test_future_timestamp_does_not_turn_yesterday_into_todays_snapshot(tmp_path, monkeypatch):
    tm = clock(monkeypatch, "2026-12-31 23:58")
    root, product, listing = setup(tmp_path, monkeypatch)
    # The source allows up to five minutes of client clock skew.
    listing.data[2]["records"][2]["lastActivityAt"] += 180000
    with open_app(root, product, listing) as c:
        v = edit(c, {"revision": 0}, "update")
        assert len(v["suggested"]) == 4
        tm[0] = moment("2027-01-01 00:02")
        assert not request(c, "portfolio")["suggested"]
        r = request(
            c, "portfolio/ask", area=None, revision=v["revision"], question="今天哪些工作区有更新？"
        )
        assert "叶片" not in r["answer"] and "无法确认" in r["answer"]
        assert listing.calls == 1 and product.calls == 0


def test_suggestions_are_only_the_additional_activities(tmp_path, monkeypatch):
    clock(monkeypatch, "2026-12-31 23:58")
    root, product, listing = setup(tmp_path, monkeypatch)
    with open_app(root, product, listing) as c:
        v = edit(c, {"revision": 0}, "update")
        a, b, d, _, e, *_ = v["snapshot"]["areas"]
        v = edit(c, v, "select", action="include", areas=[a["id"], b["id"]])
        v = edit(c, v, "select", action="remove", areas=[a["id"]])
        v = edit(c, v, "finish", area=d["id"], release="V7.5")
        assert len(v["suggested"]) == 2
        r = request(c, "portfolio/ask", area=e["id"], revision=v["revision"], question="今天有更新吗？")
        assert all(x["name"] in r["answer"] for x in (a, b, d, e))
        for q in ("在做哪些？", "哪些已完成？", "这个工作区今天有活动吗？", "哪些项目今天上线了？"):
            record = request(c, "portfolio/ask", area=e["id"], revision=v["revision"], question=q)
            assert "上海日期" not in record["evidence"]
        assert request(c, "portfolio") == v and listing.calls == 1
