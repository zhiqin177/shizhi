"""Stage 2-3. Offline by default. Only five exact, published examples may enter one approved call."""

import os
import sys
import tempfile
import time
from datetime import date, datetime
from pathlib import Path

# Resolve the sibling backend even when this is the first script imported.
_BACKEND = str(Path(__file__).resolve().parents[1] / "backend")
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)

from app.core.config import OWNER, Paths
from app.schemas.briefs import Reading
from app.schemas.contracts import JobView, Material, Provider, State
from app.services.permissions import verified_examples
from demo_briefs import EVENING_OFFSET, prepare, recent_noon
from example_data import A, C, invoke
from smoke import CLOCK, PRODUCT, append_record, markdown, reserve
from smoke_library import NAMES, preflight, service

STAGE = "阶段2-3"
EVIDENCE = PRODUCT / "docs/evidence" / STAGE
BATCH = "briefs-2-3-once-20261223"


def materials(issue: Reading):
    if (
        not issue.issue
        or issue.issue.kind != "noon"
        or issue.pending != 1
        or issue.total != 3
        or len(issue.items) != 3
        or len(issue.actions) != 2
        or issue.incomplete
        or issue.offset
    ):
        raise ValueError("午报范围变化")
    items = {}
    for row in issue.items:
        if (
            row.state != "available"
            or row.missing
            or row.late
            or row.revision != "import"
            or not row.sources
            or row.published_at >= issue.issue.cutoff
        ):
            raise ValueError("存在未验证或非本期条目")
        ref = {"question": "R1", "competitor": "R2", "investigation": "R3"}.get(
            row.category
        )
        if not ref or ref in items:
            raise ValueError("研究分类变化")
        items[ref] = Material(ref=ref, category="research", text=row.excerpt)
    for action in issue.actions:
        ref = {A: "P1", C: "P2"}.get(action.name)
        if (
            not ref
            or ref in items
            or action.confirmed_at > issue.issue.cutoff
            or action.risk
        ):
            raise ValueError("项目快照变化")
        deadline = "截止日未定"
        if action.due:
            due = date.fromisoformat(action.due)
            deadline = f"已确认截止日为 {due.month} 月 {due.day} 日"
        text = f"项目 {ref} 处于{action.stage}阶段，{deadline}。下一步是{action.next_step}。"
        items[ref] = Material(ref=ref, category="project", text=text)
    return verified_examples([items[m] for m in NAMES])


def snapshot(client, noon):
    issue = Reading.model_validate(invoke(client, "GET", "briefs?cutoff=" + str(noon)))
    evening = Reading.model_validate(
        invoke(client, "GET", "briefs?cutoff=" + str(noon + EVENING_OFFSET))
    )
    if (
        not evening.issue
        or not evening.issue.catch_up
        or not any(item.late for item in evening.items)
        or not any(item.missing for item in evening.items)
    ):
        raise ValueError("样例中缺少需排除的晚报内容")
    return materials(issue)


def save_examples(job):
    stamp = datetime.fromtimestamp(job.created_at / 1000, CLOCK).strftime(
        "%Y%m%d-%H%M%S"
    )
    path = PRODUCT / "docs/阶段文档" / f"{STAGE}午报对照-{stamp}.md"
    lines = [
        "# 拾知 · 虚构午报与真实摘要",
        "",
        f"使用 ChatGPT 订阅和 {job.model}，只发送一次，重试 {job.usage.retries} 次。已从本机独立实例重启读回。",
        "",
        "从已出刊的午报读取 3 条摘录和 2 项已确认进度。只发送下表中间列的虚构材料及其编号、分类。未发送晚报、未核对的改期、配对数据或个人资料。",
        "",
        "| 用途 | 午报中选定的虚构材料 | 模型实际返回与引用 |",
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
    with tempfile.TemporaryDirectory(prefix="shizhi-issue-check-") as temp:
        noon = recent_noon()
        config = prepare(Path(temp).resolve(), noon)
        with service(config.paths) as client:
            invoke(client, "POST", "session", invite_code=config.read().invite)
            expected = snapshot(client, noon)
            invoke(client, "DELETE", "session")
    print("虚构午报离线检查通过，未检查订阅或发起模型请求。")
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
    instance = Path(tempfile.mkdtemp(dir=data, prefix="check-briefs-"))
    # Sources in the synthetic seed must be in a disposable folder outside the product root.
    from app.core.config import Config
    from demo_briefs import materialize
    from demo_briefs import service as initial_service

    paths = Paths(instance / "data", instance / ".env")
    settings = Config(paths).read()
    with (
        tempfile.TemporaryDirectory(prefix="shizhi-issue-input-") as sample,
        initial_service(paths, noon) as seed_client,
    ):
        invoke(seed_client, "POST", "session", invite_code=settings.invite)
        materialize(seed_client, Path(sample).resolve(), noon)
        invoke(seed_client, "DELETE", "session")
    with service(paths) as client:
        invoke(client, "POST", "session", invite_code=settings.invite)
        expected = snapshot(client, noon)
        job = client.app.state.agent.library_check(OWNER, expected)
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
            description="虚构午报与确认项目摘要",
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
