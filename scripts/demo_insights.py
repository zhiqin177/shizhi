"""Offline end-to-end replay. A temporary local Grok folder, two issues and a separate live view."""

import os
import sys
import tempfile
import time
from pathlib import Path

# Resolve the sibling backend even when this is the first script imported.
_BACKEND = str(Path(__file__).resolve().parents[1] / "backend")
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)

from app.core.config import Config, Paths
from app.models.library import Edition, Entry, Origin, Source, SyncRun
from app.repositories.owned import writing
from app.tools.daily import day
from demo_briefs import MINUTE, demo_app, materialize, recent_noon, service
from example_data import invoke, write_json
from launch import serve
from sqlalchemy import select

REPORTS = [
    (
        "官方发布",
        "弦音 2.0 · 实时字幕",
        "官方称弦音 2.0 向试用用户开放实时字幕，尚未公布正式开放时间。",
        "范围：试用用户",
        "release",
    ),
    (
        "独立评测",
        "弦音 2.0 · 转写延迟",
        "独立实测中，弦音 2.0 在安静环境下转写 12 段录音，首字延迟中位数为 220 毫秒，未测嘈杂环境。",
        "任务：短录音转写｜条件：同一手机，安静环境，12 段录音｜对照：原有转写流程｜结果：首字延迟中位数 220 毫秒｜局限：未测嘈杂环境",
        "test",
    ),
    (
        "个人反馈",
        "弦音 2.0 · 会议室体验",
        "一位用户反馈，弦音 2.0 在安静会议室里能正确分清两位说话人。",
        "场景：安静会议室",
        "meeting",
    ),
    (
        "个人反馈",
        "弦音 2.0 · 地铁体验",
        "另一位用户反馈，弦音 2.0 在地铁里漏掉了人名，属于个人体验。",
        "场景：地铁车厢",
        "train",
    ),
    (
        "产品方法",
        "AI 功能是否值得上线",
        "方法建议用同一批任务对比新旧流程，若摘要编造了截止日，先暂缓上线。",
        "",
        "method",
    ),
]


def deliver(folder, name, rows, when):
    lines = ["# Grok Bot 每日资讯 · " + day(when)]
    for role, title, body, extra, ref in rows:
        fields = [title, body, extra]
        if role == "官方发布":
            fields.append(day(when))
        fields.append("https://fixture.example/" + ref)
        lines.append("- 【" + role + "】" + "｜".join(x for x in fields if x))
    path = folder / name
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.utime(path, (when / 1000, when / 1000))


def wait(client, work):
    until = time.monotonic() + 12
    while time.monotonic() < until:
        job = invoke(client, "GET", "sync-runs/" + work["id"])
        if job["state"] == "done":
            return
        if job["state"] not in ("queued", "running"):
            raise RuntimeError("虚构日报未成功入库")
        time.sleep(0.02)
    raise RuntimeError("演练超时")


def source(client, kind, location, automatic=False):
    return invoke(
        client,
        "POST",
        "sources",
        confirm=True,
        kind=kind,
        location=str(location),
        automatic=automatic,
    )


def sync(client, grant):
    job = invoke(
        client,
        "POST",
        "sources/" + grant["id"] + "/sync",
        confirm=True,
        version=grant["version"],
    )
    wait(client, job)


def morning(client, root, noon):
    folder = root / "Grok Bot 每日投递"
    folder.mkdir()
    nine = noon - 180 * MINUTE
    scheduler = client.app.state.scheduler
    deliver(folder, "每日资讯.md", REPORTS, nine - 10 * MINUTE)
    scheduler.clock = lambda: nine - MINUTE
    src = source(client, "grok_folder", folder, True)
    scheduler.check_due()
    if invoke(client, "GET", "news")["total"]:
        raise RuntimeError("不应提前读取")
    scheduler.clock = lambda: nine
    scheduler.check_due()
    work = next(r for r in invoke(client, "GET", "sources") if r["id"] == src["id"])
    wait(client, work["recent"])
    if invoke(client, "GET", "briefs")["news_total"] != 5:
        raise RuntimeError("日报未正确拆分")
    # A separate, already authorized fictional export for on-demand concept lookup.
    path = write_json(
        root / "概念问答.json",
        {
            "messages": [
                {
                    "role": "user",
                    "text": "什么是 RAG？",
                    "requestId": "rag",
                    "timestampMs": nine + MINUTE,
                },
                {
                    "role": "assistant",
                    "text": "检索增强生成（RAG）先找到和问题相关的资料，再把它们交给模型作为回答的依据。引用仍需核对。",
                    "requestId": "rag",
                    "timestampMs": nine + 2 * MINUTE,
                },
                {
                    "role": "user",
                    "text": "什么是复利？",
                    "requestId": "interest",
                    "timestampMs": nine + 3 * MINUTE,
                },
                {
                    "role": "assistant",
                    "text": "复利是把已产生的利息也计入下一期计息的基数。",
                    "requestId": "interest",
                    "timestampMs": nine + 4 * MINUTE,
                },
            ]
        },
    )
    concepts = source(client, "orca_export", path)
    sync(client, concepts)
    # Align the two simulated imports with the same replay clock as the original five entries.
    with writing(client.app.state.db) as db:
        for origin in db.scalars(
            select(Origin).where(Origin.source_id == concepts["id"])
        ):
            entry = db.get(Entry, origin.entry_id)
            entered = entry.published_at + MINUTE
            entry.created_at = entry.updated_at = origin.created_at = (
                origin.observed_at
            ) = entered
            for edition in db.scalars(
                select(Edition).where(Edition.entry_id == entry.id)
            ):
                edition.created_at = edition.observed_at = entered
        grant = db.get(Source, concepts["id"])
        grant.created_at = nine
        grant.last_attempt = grant.last_success = nine + 5 * MINUTE
        for run in db.scalars(select(SyncRun).where(SyncRun.source_id == grant.id)):
            run.created_at = run.started_at = run.finished_at = grant.last_success


def seed_insights(client, root, noon):
    materialize(client, root, noon, before_publish=morning)
    evening_updates(client, root, noon)


def evening_updates(client, root, noon):
    scheduler = client.app.state.scheduler
    folder = root / "Grok Bot 每日投递"
    src = next(
        r for r in invoke(client, "GET", "sources") if r["kind"] == "grok_folder"
    )
    # Later additions use explicit local sync. They must never enter the noon issue.
    for index, row in enumerate(
        [
            (
                "官方发布",
                "弦音 2.1 · 语音模型",
                "弦音 2.1 增加标点恢复，官方尚未公布延迟数据。",
                "范围：小范围试用",
                "voice",
            ),
            (
                "官方发布",
                "星图 1.0 · 图像理解",
                "星图 1.0 新增图表解读，首批开放给桌面用户。",
                "范围：桌面用户",
                "vision",
            ),
        ]
    ):
        at = noon + (362 + index * 3) * MINUTE
        scheduler.clock = lambda moment=at: moment
        # Use delivery time in the absence of an exact original publication date.
        path = folder / ("晚间补充" + str(index) + ".md")
        path.write_text(
            "# Grok Bot 每日资讯 · "
            + day(at)
            + "\n- 【"
            + row[0]
            + "】"
            + "｜".join([*row[1:4], "https://fixture.example/" + row[-1]])
        )
        os.utime(path, (at / 1000, at / 1000))
        sync(client, src)
    scheduler.clock = lambda: noon + 368 * MINUTE
    if invoke(client, "GET", "briefs")["news_total"] != 2:
        raise RuntimeError("晚间增量不符")


def prepare(root, noon):
    paths = Paths(root / "data", root / ".env")
    if paths.data.exists() or paths.env.exists():
        raise RuntimeError("只允许在空的体验目录运行")
    config = Config(paths)
    with service(paths, noon) as client:
        invoke(client, "POST", "session", invite_code=config.read().invite)
        seed_insights(client, root, noon)
        invoke(client, "DELETE", "session")
    return config


def inspection(config, noon, reader):
    return demo_app(config, noon, reader, at=noon + 368 * MINUTE)


def main():
    from reader_host import preview

    with tempfile.TemporaryDirectory(prefix="shizhi-insights-") as folder:
        noon = recent_noon()
        config = prepare(Path(folder).resolve(), noon)
        print(
            "本机虚构体验 · 从「资讯与方法」查看 Grok Bot 日报。本次不会连接个人来源或调用模型。"
        )
        return serve(
            config, inspection(config, noon, preview), port=0, section="/#news"
        )


if __name__ == "__main__":
    sys.exit(main())
