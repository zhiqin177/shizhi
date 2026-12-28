"""Fictional receipts only. Never delete an enclosing report to suppress a machine fragment."""

import pytest
from test_final_news_original import receive
from test_reading_feed import dates, detail, page

from app.core.config import OWNER
from app.models.library import Entry
from app.tools import daily

INVALID = (
    "���ù���¿���",
    "æ–°é—»å‘å¸ƒä¸Žæ›´æ–°",
    '{"event":"tool_result","id":"demo","result":{"progress":42}}',
    'data: {"delta":"work in progress","type":"assistant_event"}',
    "2026-12-27T12:01:00Z INFO worker=collect step=1 rc=0",
    "[Agent mail. Test task notice]",
    "请继续在示例分支补齐日历提醒，并重跑集成测试",
    "你要重新配置的是哪个程序？请发截图并说明应用名称。",
    r"\u4e00\u4e8c\u4e09\u56db\u4e94\u516d",
)


@pytest.mark.parametrize("body", INVALID)
def test_exclude_non_story_payload_before_promotion(body):
    text = "1. 示例平台更新发布公告｜" + body
    assert daily.parts(text, 1700000000000, 1700000000000) == []


def test_block_isolated_machine_rows_keep_real_prose_and_raw_receipt(user):
    tail = "末段复核。只有收到两份有效报文时，才可以比较每秒处理的文件数。"
    first = '虚构技术通讯称，API 报文包含字段 {"count": 2}。错误码 503 表示服务暂时不可用。'
    second = "平均耗时由 5 ms 降至 4 ms，测试样本仍然有限。" * 72 + tail
    report = (
        "# 今日 AI 资讯简报\n\n1. **文桥更新文件索引**\n   - "
        + first
        + "\n   - "
        + second
        + "\n   - 来源：https://news.example/valid\n\n"
        + "2. **机器输出**\n   - "
        + INVALID[2]
        + "\n   - 来源：https://news.example/raw\n\n"
        + "3. **女足联赛发布新赛历**\n   - 周五晚的比赛改在下午进行。\n   - 来源：https://news.example/sport"
    )
    eid, _ = receive(user, report)
    with user.state.db() as db:
        stored = db.get(Entry, eid)
        assert stored.owner_id == OWNER and INVALID[2] in stored.body
    feed = page(user, daily_only=True)
    assert {row["title"] for row in feed["items"]} == {"文桥更新文件索引", "女足联赛发布新赛历"}
    assert sum(d["count"] for d in dates(user, daily_only=True)["days"]) == 2
    assert not page(user, daily_only=True, q="tool_result")["items"]
    (hit,) = page(user, daily_only=True, q="末段复核")["items"]
    original = hit["daily_original"]
    assert original["text"] == first + "\n" + second
    assert original["url"] == "https://news.example/valid" and original["report"]["id"] == eid
    assert detail(user, hit["key"], daily_only=True)["item"]["daily_original"] == original
    assert {row["daily_original"]["report"]["position"] for row in feed["items"]} == {1, 3}
