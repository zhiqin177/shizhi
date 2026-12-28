"""Stage 2-4. Compare only the five fixed daily clips. No real model or account access by default."""

import os
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

# Resolve the sibling backend even when this is the first script imported.
_BACKEND = str(Path(__file__).resolve().parents[1] / "backend")
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)

from app.core.config import OWNER, Config, Paths, secret_in
from app.schemas.contracts import JobView, Provider, State
from app.services.permissions import verified_insights
from daily_clips import NAMES, SOURCES, materials, snapshot
from demo_briefs import recent_noon
from demo_briefs import service as initial_service
from demo_insights import prepare, seed_insights
from example_data import invoke
from smoke import CLOCK, PRODUCT, append_record, markdown, reserve
from smoke_library import service

__all__ = ["SOURCES", "materials", "offline", "once", "preflight", "save_examples"]

STAGE = "阶段2-4"
EVIDENCE = PRODUCT / "docs/evidence" / STAGE
BATCH = "insights-2-4-once-20261223"


def preflight(view, settings, expected):
    if (
        view.provider != Provider.CHATGPT
        or view.target != "ChatGPT · Codex"
        or not view.model
        or not view.can_confirm
        or view.state != State.WAITING
        or view.error
        or view.purpose != "summary"
        or view.categories != ["public"]
        or not view.revision
        or settings.public.metered_allowed
        or settings.public.has_key
        or view.materials != verified_insights(expected)
        or any(secret_in(m.text, settings.invite) for m in view.materials)
    ):
        raise SystemExit("未能确认订阅额度或虚构材料。已停止，未确认推理请求。")


def save_examples(job):
    stamp = datetime.fromtimestamp(job.created_at / 1000, CLOCK).strftime(
        "%Y%m%d-%H%M%S"
    )
    path = PRODUCT / "docs/阶段文档" / f"{STAGE}日报对照-{stamp}.md"
    lines = [
        "# 拾知 · Grok Bot 虚构日报与真实摘要",
        "",
        f"使用 ChatGPT 订阅和 {job.model}，只发送一次，重试 {job.usage.retries} 次。已从本机独立实例重启读回。",
        "",
        "拾知在模拟的上海时间 09:00 读取虚构文件，从午报中选出下表中间列的 5 条摘录。只发送这五条虚构材料及其编号和分类。研究、项目、链接、偏好及个人文件都未发送。",
        "",
        "| 用途 | 从本机日报提取的虚构材料 | 模型实际返回与引用 |",
        "| --- | --- | --- |",
    ]
    for item in job.materials:
        outputs = [
            markdown(p.text) + " （" + "、".join(p.refs) + "）"
            for p in job.summary.items
            if item.ref in p.refs
        ]
        lines.append(
            f"| {item.ref} · {NAMES[item.ref]} | {markdown(item.text)} | {' / '.join(outputs) or '缺失'} |"
        )
    lines.extend(["", "本轮独立质量检查。日常出刊与手机阅读不触发这些调用。"])
    with path.open("x", encoding="utf-8") as stream:
        stream.write("\n".join(lines) + "\n")
    print("保存对照文档", path.name)


def offline():
    with tempfile.TemporaryDirectory(prefix="shizhi-insights-check-") as temp:
        noon = recent_noon()
        config = prepare(Path(temp).resolve(), noon)
        with service(config.paths) as client:
            invoke(client, "POST", "session", invite_code=config.read().invite)
            expected = snapshot(client, noon)
            invoke(client, "DELETE", "session")
    print("虚构日报离线检查通过，未检查订阅或发起模型请求。")
    for item in expected:
        print(item.ref, item.text)
    return 0


def once():
    if "SHIZHI_INSTANCE_DIR" in os.environ:
        raise SystemExit("禁止使用外部指定的实例目录。")
    data = Paths.local().data
    if data.is_symlink() or (data / "smoke").is_symlink() or EVIDENCE.is_symlink():
        raise SystemExit("数据位置不安全。")
    if (data / "smoke" / (BATCH + ".json")).exists() or (
        EVIDENCE / "冒烟记录.md"
    ).exists():
        raise SystemExit("本次授权已经使用，禁止重发。")
    data.mkdir(mode=0o700, exist_ok=True)
    noon = recent_noon()
    instance = Path(tempfile.mkdtemp(dir=data, prefix="check-insights-"))
    # Sources in the synthetic seed must be in a disposable folder outside the product root.
    paths = Paths(instance / "data", instance / ".env")
    settings = Config(paths).read()
    with (
        tempfile.TemporaryDirectory(prefix="shizhi-insights-input-") as sample,
        initial_service(paths, noon) as seed_client,
    ):
        invoke(seed_client, "POST", "session", invite_code=settings.invite)
        seed_insights(seed_client, Path(sample).resolve(), noon)
        invoke(seed_client, "DELETE", "session")
    with service(paths) as client:
        invoke(client, "POST", "session", invite_code=settings.invite)
        expected = snapshot(client, noon)
        job = client.app.state.agent.insight_check(OWNER, expected)
        preflight(job, settings, expected)
        route = "jobs/" + job.id
        reserve(data, BATCH, job)
        invoke(
            client,
            "POST",
            route + "/confirm",
            confirm=True,
            revision=job.revision,
            accept_metered=False,
        )
        until = time.monotonic() + settings.timeout + 55
        while time.monotonic() < until:
            result = JobView.model_validate(invoke(client, "GET", route))
            if result.state not in (State.RUNNING, State.QUEUED):
                break
            time.sleep(0.2)
        else:
            raise SystemExit("已停止等待，禁止重发。")
        invoke(client, "DELETE", "session")
    verified = False
    try:
        with service(paths) as restarted:
            invoke(restarted, "POST", "session", invite_code=settings.invite)
            stored = JobView.model_validate(invoke(restarted, "GET", route))
            verified = (
                stored == result
                and stored.materials == expected == snapshot(restarted, noon)
                and stored.provider == Provider.CHATGPT
                and result.usage.retries == 0
                and result.usage.structure == "valid"
                and bool(result.summary)
                and len(result.summary.items) == 5
                and sorted(tuple(p.refs) for p in result.summary.items)
                == sorted((r,) for r in NAMES)
            )
            invoke(restarted, "DELETE", "session")
    finally:
        passed = append_record(
            result,
            verified,
            stage=STAGE,
            evidence=EVIDENCE,
            description="Grok Bot 虚构日报摘要",
        )
    if not passed:
        print(
            "单次验证未通过，不重发。",
            result.error.code if result.error else "输出或重开检查不符",
        )
        return 1
    save_examples(result)
    print("一次真实请求，五项独立引用，重启核对一致。")
    return 0
