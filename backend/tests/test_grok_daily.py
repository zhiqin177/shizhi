"""Only synthetic local files. No network access or host timezone changes."""

import base64
import json
import os
import threading
from datetime import datetime
from types import SimpleNamespace

import pytest
from conftest import FakeAccounts, open_client, sign_in
from library_support import call, consent, grant, launch, sync, wait
from sqlalchemy import func, select

from app.core.config import OWNER
from app.main import create_app
from app.models.insights import Article
from app.models.library import Source, SyncRun
from app.models.tables import Job
from app.services.research import SHANGHAI
from app.tools import conversations, daily

MINUTE = 60000
DAY = 1440 * MINUTE
NINE = int(datetime(2026, 12, 31, 9, tzinfo=SHANGHAI).timestamp() * 1000)
MORNING = "# Grok Bot AI 日报 · 2026-12-31\n"
A = "- 【官方发布】弦音 2.0｜语音模型上线字幕。｜2026-12-30｜https://release.example/sound"
B = "- 【独立评测】弦音 2.0｜12 段录音平均 220 毫秒。｜任务：转写｜对照：本机方案｜条件：同一手机｜结果：220 毫秒｜局限：只测安静环境｜https://test.example/result"
C = "- 【网评】弦音 2.0｜在地铁上会漏词。｜https://reader.example/no"
D = "- 【网评】弦音 2.0｜在会议室效果很好。｜https://reader.example/yes"
E = "- 【官方发布】弦音 2.1｜增加标点。｜https://release.example/new"
F = "- 【产品方法】评估 AI 功能是否值得上线｜用一组样本比较两个流程。｜https://pm.example/eval"


def deliver(path, *lines, at=NINE - MINUTE):
    path.write_text("# Grok Bot AI 日报 · " + daily.day(at) + "\n" + "\n".join(lines))
    os.utime(path, (at / 1000, at / 1000))
    return path


def check(t, at):
    t.now = at
    t.state.scheduler.check_due()
    task = call(t, "sources")[0]["recent"]
    if task:
        return wait(t, task)


def test_shanghai_due_once_no_early_read_and_no_recollection(t, monkeypatch):
    source = grant(t, "grok_folder", t.folder, automatic=True)
    deliver(t.folder / "每日新闻.md", A, B, C, D, E, F)
    reads = []
    original = daily.read_bytes

    def track(path, *args):
        reads.append(path)
        return original(path, *args)

    monkeypatch.setattr(daily, "read_bytes", track)
    assert check(t, NINE - 1) is None and not reads
    result = check(t, NINE)
    assert result["state"] == "done" and result["stats"]["added"] == 1
    assert len(reads) == 1
    for minutes in (1, 5, 10, 30, 60):
        assert check(t, NINE + minutes * MINUTE)["id"] == result["id"]
    for _ in range(2):
        assert call(t, "news")["total"] == 3
        assert call(t, "briefs")["news_total"] == 6
        assert call(t, "briefs")["total"] == 0
    assert check(t, NINE + 600 * MINUTE)["id"] == result["id"]
    assert call(t, "briefs")["news_total"] == 0
    assert t.state.scheduler.publish() == 2
    assert call(t, "briefs", cutoff=NINE + 180 * MINUTE)["news_total"] == 6
    with t.state.db() as db:
        assert not db.scalar(select(Job))
        assert db.scalar(select(func.count()).select_from(SyncRun)) == 1
    assert len(reads) == 1
    sync(t, source)
    assert len(reads) == 1
    assert call(t, "library", source="grok_daily")["total"] == 1


def test_late_delivery_stops_after_first_success(t):
    grant(t, "grok_folder", t.folder, automatic=True)
    first = check(t, NINE)
    assert first["state"] == "partial" and first["reason"] == "daily_missing"
    assert not call(t, "sources")[0]["last_success"]
    deliver(t.folder / "日报.md", A, at=NINE + MINUTE)
    assert check(t, NINE + 9 * MINUTE)["id"] == first["id"]
    second = check(t, NINE + 10 * MINUTE)
    assert second["id"] != first["id"] and second["state"] == "done"
    assert check(t, NINE + 60 * MINUTE)["id"] == second["id"]
    assert call(t, "news")["groups"][0]["topic"] == "弦音-2.0"


def test_no_delivery_stops_at_ten_manual_can_catch_up(t):
    src = grant(t, "grok_folder", t.folder, automatic=True)
    results = [check(t, NINE + i * MINUTE) for i in (0, 10, 30, 60)]
    assert len({item["id"] for item in results}) == 4
    deliver(t.folder / "日报.md", A, at=NINE + 61 * MINUTE)
    assert check(t, NINE + 62 * MINUTE)["id"] == results[-1]["id"]
    assert not call(t, "news")["groups"]
    assert sync(t, src)["added"] == 1


def test_wake_after_noon_and_next_day_same_file_keeps_prior(t):
    path = deliver(t.folder / "grok.md", A)
    grant(t, "grok_file", path, automatic=True)
    assert check(t, NINE + 300 * MINUTE)["state"] == "done"
    t.state.scheduler.publish()
    assert call(t, "briefs", cutoff=NINE + 180 * MINUTE)["news_total"] == 0
    assert call(t, "briefs")["news"][0]["late"]
    deliver(path, E, at=NINE + DAY - MINUTE)
    assert check(t, NINE + DAY - MINUTE)["stats"]["added"] == 1
    assert call(t, "news")["total"] == 1
    check(t, NINE + DAY)
    assert call(t, "news")["total"] == 2
    assert call(t, "library", source="grok_daily")["total"] == 2


def test_manual_grant_and_pause_do_not_authorize_future_scans(t):
    src = grant(t, "grok_folder", t.folder)
    deliver(t.folder / "每日资讯.txt", E)
    assert check(t, NINE) is None
    off = call(t, "sources/" + src["id"], "PATCH", enabled=False, **consent(src))
    assert check(t, NINE + 60 * MINUTE) is None
    launch(t, off, 409)
    assert not call(t, "news")["groups"]


def test_pause_during_read_rolls_back_intake(t, monkeypatch):
    src = grant(t, "grok_file", deliver(t.folder / "日报.md", A))
    start = threading.Event()
    release = threading.Event()
    old = daily.read_bytes

    def paused(*args):
        raw = old(*args)
        start.set()
        assert release.wait(7)
        return raw

    monkeypatch.setattr(daily, "read_bytes", paused)
    job = launch(t, src)
    try:
        assert start.wait(6)
        call(t, "sources/" + src["id"], "PATCH", enabled=False, **consent(src))
    finally:
        release.set()
    assert wait(t, job)["state"] == "paused"
    t.state.scheduler.pool.submit(lambda: None).result(5)
    assert not call(t, "news")["total"] and not call(t, "library")["total"]


def test_native_cache_unpaired_bot_daily_not_general_questions(t, monkeypatch):
    cache = t.folder
    key = (
        base64.b32encode(b"sand.client.abc.grok.transcript.demo").decode().lower().rstrip("=") + ".blob"
    )
    ms = NINE - MINUTE

    def row(text, **values):
        return dict(timestampMs=ms, message={"content": text}, **{"role": "assistant", **values})

    messages = [
        row(MORNING + A),
        row(MORNING + B, role="user"),
        row(MORNING + C, status="streaming"),
        row(MORNING + D, role="tool"),
        row("一般对话不应进日报。"),
        row(MORNING + E, role="system"),
        row(MORNING + F, truncated=True),
    ]
    (cache / key).write_text(json.dumps({"value": {"entries": messages}}))
    (cache / "unrelated.blob").write_text("ignore")
    monkeypatch.setattr(
        conversations,
        "local_location",
        lambda kind: cache if kind == "grok" else pytest.fail("wrong location"),
    )
    grant(t, "grok_daily", automatic=True)
    assert check(t, NINE)["state"] == "done"
    rows = call(t, "library")["items"]
    assert len(rows) == 1 and "字幕" in rows[0]["excerpt"]
    assert len(call(t, "news")["groups"][0]["evidence"]) == 1
    assert call(t, "library", source="grok")["total"] == 0


def test_only_named_location_and_not_other_files_or_day_history(t):
    deliver(t.folder / "早报.md", A)
    deliver(t.folder / "日报-上月.md", E, at=NINE - 30 * DAY)
    nested = t.folder / "nested"
    nested.mkdir()
    deliver(nested / "日报.md", B)
    (t.folder / "私人便签.txt").write_text("不带标题的普通文字")
    (t.folder / "不是正文.pdf").write_text(MORNING + F)
    grant(t, "grok_folder", t.folder, automatic=True)
    assert check(t, NINE)["state"] == "partial"
    assert call(t, "news")["total"] == 1
    assert call(t, "library")["total"] == 1
    assert "字幕" in call(t, "news")["groups"][0]["evidence"][0]["excerpt"]


def test_json_delivery_has_source_trace_and_safe_link(t):
    path = t.folder / "bot.json"
    path.write_text(
        json.dumps(
            {
                "date": "2026-12-31",
                "items": [
                    {
                        "type": "benchmark",
                        "model": "DeepSeek",
                        "version": "V3.1",
                        "title": "同台实测",
                        "summary": "识别耗时测量",
                        "result": "120 毫秒",
                        "url": "https://test.example/deep",
                    }
                ],
            }
        )
    )
    os.utime(path, ((NINE - MINUTE) / 1000,) * 2)
    src = grant(t, "grok_file", path)
    assert sync(t, src)["added"] == 1
    result = call(t, "news")["groups"][0]
    assert result["topic"] == "DeepSeek-V3.1"
    article = result["evidence"][0]
    assert article["facts"]["result"] == "120 毫秒"
    assert article["origin_ids"] == [call(t, "library")["items"][0]["id"]]
    assert call(t, "news/" + article["id"]) == result


@pytest.mark.parametrize(
    "value",
    [
        "http://a.example/a",
        "file:///etc/no",
        "https://user@bad.example/x",
        "https://bad.local/a",
        "https://host.lan",
        "https://127.0.0.1/",
        "javascript:bad",
        "https://localhost",
        "https://example.org/a?token=abc",
        "https://bad.org/%0a",
        "https://bad.org:8888/a",
        "https://good.org/a%5cb",
        "https://host.com/a/../b",
        "https://host.com//host2.com",
    ],
)
def test_never_forward_unsafe_links(value):
    assert daily.public_link(value) == ""


def test_survives_restart_when_nine_oclock_missed(paths, tmp_path):
    now = NINE - MINUTE
    chosen = deliver(tmp_path / "daily.md", A, at=now)
    for i in range(3):
        with open_client(create_app(paths, clock=lambda at=now: at, accounts=FakeAccounts())) as client:
            sign_in(client)
            obj = SimpleNamespace(client=client, state=client.app.state)
            if not i:
                grant(obj, "grok_file", chosen, automatic=True)
                assert check(obj, now) is None
                now = NINE + 93 * MINUTE
            else:
                obj.state.scheduler.check_due()
                task = wait(obj, call(obj, "sources")[0]["recent"])
                assert task["state"] == "done"
                with obj.state.db() as db:
                    assert db.scalar(select(func.count()).select_from(SyncRun)) == 1
                    assert db.scalar(select(func.count()).select_from(Article)) == 1
                    assert db.scalar(select(Source.owner_id)) == OWNER


def test_switch_daily_grant_renews_without_backfill_and_across_restart(paths, tmp_path, monkeypatch):
    folder = tmp_path / "日报"
    folder.mkdir()
    reads = []
    original = daily.read_bytes

    def track(path, *args):
        reads.append(path.name)
        return original(path, *args)

    monkeypatch.setattr(daily, "read_bytes", track)
    t = SimpleNamespace(now=NINE - MINUTE)

    def app():
        return open_client(create_app(paths, clock=lambda: t.now, accounts=FakeAccounts()))

    with app() as client:
        t.client = client
        t.state = client.app.state
        sign_in(client)
        src = grant(t, "grok_folder", folder, automatic=True)
        deliver(folder / "日报1.md", A)
        assert check(t, NINE)["state"] == "done"
    with app() as client:
        t.client = client
        t.state = client.app.state
        sign_in(client)
        source = call(t, "sources")[0]
        assert source["automatic"] and source["enabled"] and source["version"] == src["version"]
        deliver(folder / "日报2.md", B, at=NINE + DAY - MINUTE)
        check(t, NINE + DAY)
        assert reads == ["日报1.md", "日报2.md"]
        paused = call(
            t, "sources/" + src["id"], "PATCH", enabled=False, automatic=False, **consent(source)
        )
        assert not paused["enabled"] and not paused["automatic"]
    with app() as client:
        t.client = client
        t.state = client.app.state
        sign_in(client)
        deliver(folder / "日报3.md", C, at=NINE + 2 * DAY - MINUTE)
        check(t, NINE + 2 * DAY)
        assert not call(t, "sources")[0]["enabled"] and len(reads) == 2
        assert call(t, "news")["groups"][0]["total"] == 2
        # An out-of-date tab cannot re-enable a paused grant or silently redirect it.
        patch = "sources/" + src["id"]
        call(t, patch, "PATCH", 409, enabled=True, automatic=True, **consent(src))
        call(
            t,
            patch,
            "PATCH",
            422,
            enabled=True,
            automatic=True,
            location=str(tmp_path),
            **consent(paused),
        )
        call(
            t,
            patch,
            "PATCH",
            422,
            enabled=True,
            automatic=True,
            confirm=False,
            version=paused["version"],
        )
        deliver(folder / "日报4.md", D, at=NINE + 3 * DAY - MINUTE)
        t.now = NINE + 3 * DAY - 100
        call(t, patch, "PATCH", enabled=True, automatic=True, **consent(paused))
        check(t, t.now)
        assert len(reads) == 2
        check(t, NINE + 3 * DAY)
        group = call(t, "news")["groups"][0]
        assert group["total"] == 3 and "地铁" not in str(group) and "会议室" in str(group)
        assert not t.state.accounts.calls


def test_reopen_before_nine_after_missed_day_waits_for_nine(t, monkeypatch):
    grant(t, "grok_folder", t.folder, automatic=True)
    deliver(t.folder / "昨日早报.md", A)
    deliver(t.folder / "今日早报.md", E, at=NINE + DAY - MINUTE)
    with monkeypatch.context() as local:
        local.setattr(daily, "read_bytes", lambda *_: pytest.fail("read before 09:00"))
        assert check(t, NINE + DAY - 1) is None
    assert check(t, NINE + DAY)["stats"]["added"] == 2
    assert len(call(t, "news")["groups"]) == 2


@pytest.mark.parametrize(
    "headline",
    [
        "怎么设置 Grok Bot 早报？",
        "以下是设置每日资讯的方法",
        "系统已为你创建定时任务，每天上午发送 AI 动态",
        "每日简报模板",
        "关于个人预算的看法",
    ],
)
def test_daily_cache_does_not_import_instructions_or_unrelated_answers(headline):
    from app.services.research import Message

    text = headline + "\n1. 选择时间。\n2. 可以接收每日资讯。"
    row = Message("T", "e", "assistant", text, NINE, 1)
    assert not daily.deliveries([row])


def test_grok_export_requires_reliable_dates_and_complete_replies(t):
    path = t.folder / "早上消息.jsonl"
    messages = [
        {"role": "assistant", "text": "# 每日资讯\n" + C},
        {"role": "assistant", "text": MORNING + A},
        {"role": "assistant", "text": "# 每日资讯 · 2026-13-99\n" + D},
        {"role": "user", "text": "整理今天的 AI 资讯", "requestId": "r", "timestampMs": NINE - MINUTE},
        {
            "role": "assistant",
            "text": "下面是今日更新\n" + B,
            "requestId": "r",
            "timestampMs": NINE - MINUTE,
        },
        {"role": "assistant", "text": "普通答复\n" + E, "requestId": "s", "timestampMs": NINE - MINUTE},
        {
            "role": "assistant",
            "text": "# 今日资讯\n" + F,
            "status": "streaming",
            "timestampMs": NINE - MINUTE,
        },
    ]
    path.write_text("\n".join(json.dumps(m) for m in messages))
    grant(t, "grok_file", path, automatic=True)
    assert check(t, NINE)["stats"]["added"] == 2
    assert call(t, "news")["total"] == 1
    assert {e["kind"] for e in call(t, "news")["groups"][0]["evidence"]} == {
        "announcement",
        "benchmark",
    }


def test_folder_does_not_promote_unmarked_json_lists(t):
    path = t.folder / "杂项.json"
    path.write_text(
        json.dumps({"title": "办公物品", "items": [{"title": "普通清单", "summary": "不应进入日报"}]})
    )
    grant(t, "grok_folder", t.folder, automatic=True)
    result = check(t, NINE)
    assert result["state"] == "failed" and result["reason"] == "daily_format"
    assert call(t, "news")["total"] == call(t, "library")["total"] == 0


def test_source_link_redirection_refused_after_toggle(t, tmp_path):
    file = deliver(t.folder / "早报.md", A)
    grant(t, "grok_file", file, automatic=True)
    file.unlink()
    file.symlink_to(deliver(tmp_path / "其他.md", E))
    task = check(t, NINE)
    assert task["state"] == "failed" and task["reason"] == "invalid_path"
    assert call(t, "news")["total"] == 0


def test_late_files_and_previous_success_remain_visible_on_failure(t):
    path = deliver(t.folder / "固定日报.md", A)
    grant(t, "grok_file", path, automatic=True)
    assert check(t, NINE)["state"] == "done"
    path.write_text("# 每日资讯\n- 含有不应进入报告的文字\n密码：temporary-test-value")
    result = check(t, NINE + DAY)
    assert result["state"] == "failed"
    assert call(t, "sources")[0]["last_success"] == NINE
    assert call(t, "news")["total"] == 1
    assert "temporary-test-value" not in str(call(t, "library")) + str(result)
    assert call(t, "briefs")["news_total"] == 0


@pytest.mark.parametrize(
    "text",
    [
        "以下是设置每日资讯的方法\n1. 选择时间。\n2. 确认保存。",
        "# Grok Bot 早报\n1. 打开设置\n2. 点击提醒开关。",
        "已经为你安排每日早报\n- 时间 08:50\n- 每天发送",
        "你可以按照以下步骤开启提醒\n1. 填写时间\n2. 开启开关",
        "每日资讯\n- 请前往设置页\n- 选择每天早上发送",
    ],
)
def test_instructions_do_not_count_as_a_delivery_in_any_text_channel(t, text):
    from app.services.research import Message

    messages = [
        Message("T", "u", "user", "请整理今天的 AI 资讯", NINE, 1, "r"),
        Message("T", "a", "assistant", text, NINE, 2, "r"),
    ]
    assert daily.deliveries(messages) == []
    path = t.folder / "日报.md"
    path.write_text(text)
    os.utime(path, ((NINE - MINUTE) / 1000,) * 2)
    grant(t, "grok_file", path, automatic=True)
    first = check(t, NINE)
    assert "daily_missing" in first["stats"]["issues"]
    assert call(t, "news")["total"] == call(t, "library")["total"] == 0
    deliver(path, A, at=NINE + MINUTE)
    assert check(t, NINE + 10 * MINUTE)["state"] == "done"
    assert call(t, "news")["total"] == 1


def test_intro_not_a_story_and_meaningful_headlines_retained():
    for intro in ["下面是今日更新", "以下是我为你整理的今日资讯：", "这是今天的简报。"]:
        rows = daily.parts(intro + "\n" + A + "\n" + B, NINE, NINE)
        assert [row.channel for row in rows] == ["official", "independent"]
    rows = daily.parts(
        MORNING + "- 【官方发布】弦音 2.0｜新增设置界面。｜https://release.example/x", NINE, NINE
    )
    assert len(rows) == 1 and "新增设置" in rows[0].excerpt
