"""Daily labels are public presentation only. Never send private channel names or path data."""

import pytest
import test_final_phone_delivery as delivery
from sqlalchemy import select
from test_final_phone_delivery import BODY, FINISH, FIRST, TAIL, TEXT

from app.core.config import OWNER
from app.models.insights import Article, ArticleOrigin
from app.models.library import Entry, Source
from app.repositories.owned import writing
from app.services import library
from app.services.research import digest
from app.tools import daily

device_lab = delivery.device_lab


@pytest.mark.parametrize("channel", ["grok_file", "grok_folder", "grok_daily"])
@pytest.mark.parametrize("offset", [-1, 1])
def test_two_reports_do_not_assign_a_publisher_from_the_winning_slot(device_lab, channel, offset):
    t = device_lab
    before = t.send("feed")
    private_label = "不应出现在手机的虚构渠道"
    with writing(t.state.db) as db:
        previous = db.scalars(select(Entry).filter_by(owner_id=OWNER, body=BODY)).one()
        # Use the exact time used to rank public origins, not the creation
        # time of the enclosing library entry. Exercise both receipt orders.
        received = db.scalars(
            select(ArticleOrigin.created_at)
            .join(Article, Article.id == ArticleOrigin.article_id)
            .filter(ArticleOrigin.entry_id == previous.id, Article.title == FIRST)
        ).one()
        source = Source(owner_id=OWNER, kind=channel, label=private_label, identity=digest("other"))
        db.add(source)
        db.flush()
        other = BODY.replace("虚构晚间资讯", "虚构其他渠道资讯")
        report = daily.Report("second", "虚构其他渠道资讯", other, previous.published_at)
        assert library.put_daily(db, OWNER, source, report, received + offset) == "added"
    wire = t.send("feed")
    assert wire == before
    fresh = t.send("news")
    rows = [x for x in fresh["items"] if x["story"]["title"] == FIRST]
    assert len(rows) == 1
    (row,) = rows
    assert row["original"]["text"] == TEXT
    assert (
        row["story"]["source"]
        == row["original"]["source"]
        == ("Grok Bot 日报" if channel == "grok_daily" else "每日资讯")
    )
    for forbidden in (channel, private_label, "指定文件", "专用文件夹", TAIL, FINISH):
        assert forbidden not in str(fresh)
