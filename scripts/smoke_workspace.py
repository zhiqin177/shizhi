"""Offline tests for catalog versioning and single-use submissions."""

import argparse
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

# Resolve the sibling backend even when this is the first script imported.
_BACKEND = str(Path(__file__).resolve().parents[1] / "backend")
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)

from app.api.workspace import COOKIE
from app.core.config import ALLOWED_MODEL, OWNER, secret_in
from app.core.errors import AppError
from app.models.library import now_ms
from app.models.workspace import ExampleRun
from app.repositories import sessions
from app.repositories.owned import writing
from app.schemas.contracts import Provider, State, Usage
from app.schemas.workspace import Board
from app.services import workspace_proof as proof
from fastapi.testclient import TestClient
from httpx import HTTPError
from offline_transport import accounts, dispatch, providers
from smoke import PRODUCT, append_record, markdown, reserve
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from workspace_trial.web import application, instance

ROOT = PRODUCT / "backend/tests/fixtures/workspace"

STAGE = "阶段2-6"
EVIDENCE = ROOT / "scratch"
COMPARISON = ROOT / "sample.md"
APPROVED = "635e35d1ad5537ac51d5193c74f3daa872488685529d691f1b30e2dc87920467"
BATCH = "project-26-examples-1"
CATALOG_BATCH = "project-26-catalog-review"
READING_BATCH = "project-26-reading-review"
PREVIEW_BATCH = "project-26-excerpt-review"
REVISION_BATCH = "project-26-progress-revision"
CHECKS = {
    BATCH: (None, "项目核对", None),
    CATALOG_BATCH: (BATCH, "清单修订后复核", "阶段2-6清单复核问答对照.md"),
    READING_BATCH: (
        CATALOG_BATCH,
        "项目研读联动修订复核",
        "阶段2-6项目研读复核问答对照.md",
    ),
    PREVIEW_BATCH: (
        READING_BATCH,
        "长标题与正文预览修订复核",
        "阶段2-6正文预览复核问答对照.md",
    ),
    REVISION_BATCH: (
        PREVIEW_BATCH,
        "项目识别与进度核对修订复核",
        "阶段2-6进度修订问答对照.md",
    ),
}


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def payload():
    rows = proof.materials()
    require(
        proof.edition() == APPROVED
        and len(rows) == 10
        and all(row.category == "public" for row in rows),
        "虚构样例不符，已停止。",
    )
    return rows


def safe_model(cfg, model):
    return bool(
        model
        and ALLOWED_MODEL.fullmatch(model)
        and not secret_in(model, cfg.api_key, cfg.invite)
    )


def choose_model(cfg, batch=BATCH):
    require(
        not (
            cfg.api_key
            or cfg.public.has_key
            or cfg.public.enabled
            or cfg.public.metered_allowed
        ),
        "拒绝按量设置。",
    )
    account = accounts.probe("chatgpt")
    # The revision approval rules out even a repeat of an inconclusive preflight.
    if account.state == "unknown" and batch != REVISION_BATCH:
        account = accounts.probe("chatgpt")
    require(
        account.provider == "chatgpt"
        and account.state == "available"
        and account.authenticated is True
        and account.windows
        and all(x.used_percent < 100 for x in account.windows),
        "无法核实订阅剩余额度，未调用模型。",
    )
    model = cfg.public.chatgpt_model or account.model
    require(safe_model(cfg, model) and model == account.model, "可用订阅模型未核实。")
    return model


def saved(db, batch=BATCH):
    return db.scalar(
        select(ExampleRun).where(
            ExampleRun.owner_id == OWNER, ExampleRun.batch == batch
        )
    )


def execute(db, config, job, batch=BATCH):
    require(batch in CHECKS, "未批准的验证。")
    cfg = config.read()
    materials = payload()
    with db() as session:
        previous = CHECKS[batch][0]
        if previous:
            prior = saved(session, previous)
            require(
                prior and prior.version == APPROVED and prior.state == State.DONE,
                "上一批未通过。",
            )
        require(saved(session, batch) is None, "此批次已经使用，请回看记录。")
    start = time.monotonic()
    job.model = choose_model(cfg, batch)
    with writing(db) as session:
        row = ExampleRun(
            owner_id=OWNER,
            batch=batch,
            model=job.model,
            state=State.RUNNING,
            version=APPROVED,
        )
        session.add(row)
        session.flush()
        job.id = row.id
        reserve(ROOT, batch, job)
    result = []
    try:
        require(
            cfg == config.read() and materials == payload(),
            "配置或文章发生变化，已停止。",
        )
        reply = dispatch(
            providers.SubscriptionBatch(job.model, materials),
            cfg,
            job.usage,
            instruction=proof.PROMPT,
            output_schema=proof.SHAPE,
        )
        require(
            job.usage.attempted and not job.usage.retries and reply.usage == job.usage,
            "用量信息未能复核。",
        )
        job.usage.structure = "invalid"
        points = proof.inspect(reply.text, cfg)
        result = proof.Points.model_validate_json(
            reply.text.strip().lstrip("\ufeff")
        ).model_dump()["points"]
        require(
            len(points) == len(result) == 5 and cfg == config.read(),
            "回答未通过本机复核。",
        )
        job.usage.structure = "valid"
        job.state = State.DONE
        job.summary = points
    finally:
        job.usage.elapsed_ms = int((time.monotonic() - start) * 1000)
        with writing(db) as session:
            record = saved(session, batch)
            require(
                record and record.id == job.id and record.state == State.RUNNING,
                "任务状态已变化。",
            )
            record.usage = job.usage.model_dump()
            record.result = result if job.state == State.DONE else []
            record.state = job.state
            record.ended_at = now_ms()


def replay(expected=None, *, export=False):
    payload()
    # With no current-product producer even an accidental current refresh is impossible.
    with TestClient(
        application(None, ROOT),
        base_url="http://127.0.0.1:8477",
        client=("127.0.0.1", 48213),
    ) as c:
        state = c.app.state
        cfg = state.config.read()
        with state.db() as db:
            row = db.scalar(
                select(ExampleRun)
                .where(
                    ExampleRun.owner_id == OWNER,
                    ExampleRun.state == State.DONE,
                    ExampleRun.version == APPROVED,
                    ExampleRun.batch.in_(tuple(CHECKS)),
                )
                .order_by(ExampleRun.ended_at.desc())
            )
            require(
                row
                and row.version == APPROVED
                and row.state == State.DONE
                and safe_model(cfg, row.model)
                and row.ended_at,
                "未找到已验证的回答。",
            )
            usage = Usage.model_validate(row.usage)
            require(
                usage.attempted and not usage.retries and usage.structure == "valid",
                "没有有效用量记录。",
            )
            points = proof.inspect(
                json.dumps({"points": row.result}, ensure_ascii=False), cfg
            )
            if expected:
                require(
                    row.id == expected.id
                    and row.model == expected.model
                    and usage == expected.usage
                    and points == expected.summary,
                    "重启后恢复的结果有变化。",
                )
            require(
                not proof.public_samples(db, "different-owner")[1], "问答归属未隔离。"
            )
        target = "/api/v1/workspace/state"
        require(
            c.get(target, params={"mode": "example"}).status_code == 401,
            "匿名请求未隔离。",
        )
        c.cookies.set(COOKIE, sessions.login(state.db, cfg.invite, cfg.invite))
        raw = c.get(target, params={"mode": "example"})
        require(raw.status_code == 200, "问答读取失败。")
        view = Board.model_validate(raw.json())
        require(
            view.examples == points and view.model == row.model,
            "演练页面与真实回答不符。",
        )
        if export:
            compare(view, batch=row.batch)
        return view


def compare(view, *, batch=BATCH):
    lines = [
        "# 项目核对 · 虚构文章的五道题",
        "",
        "同一篇虚构短文，现有 ChatGPT 订阅一次回答。原句由脚本逐字对照。本人可按「直接用 / 需修改 / 不可用」逐项打分，空白表示尚未打分。",
        "",
        "| 问题 | 模型回答 | 依据原句 | 本人评分 |",
        "| --- | --- | --- | --- |",
    ]
    for p in view.examples:
        lines.append(
            f"| {markdown(p.question)} | {markdown(p.answer)} | {markdown(p.quote)} |  |"
        )
    content = "\n".join(lines) + "\n"
    filename = CHECKS[batch][2]
    target = COMPARISON.with_name(filename) if filename else COMPARISON
    if not target.exists():
        with target.open("x", encoding="utf8") as f:
            f.write(content)


def once(*, catalog=False, reading=False, preview=False, revision=False):
    chosen = [
        batch
        for enabled, batch in (
            (catalog, CATALOG_BATCH),
            (reading, READING_BATCH),
            (preview, PREVIEW_BATCH),
            (revision, REVISION_BATCH),
        )
        if enabled
    ]
    require(len(chosen) <= 1, "只能指定一批复核。")
    batch = chosen[0] if chosen else BATCH
    job = SimpleNamespace(
        provider=Provider.CHATGPT,
        model="",
        id="",
        usage=Usage(),
        state=State.FALLBACK,
        summary=None,
    )
    verified = False
    try:
        with instance(ROOT) as (config, db):
            execute(db, config, job, batch)
        view = replay(job)
        verified = True
        compare(view, batch=batch)
    finally:
        if job.usage.attempted:
            append_record(
                job,
                verified,
                stage=STAGE,
                evidence=EVIDENCE,
                description=CHECKS[batch][1] + " · 虚构文章与五个固定问题",
            )
        elif not verified:
            print("本轮未进入模型请求，未生成冒烟记录。")
    return view


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--once", action="store_true")
    mode.add_argument("--catalog-once", action="store_true")
    mode.add_argument("--reading-once", action="store_true")
    mode.add_argument("--preview-once", action="store_true")
    mode.add_argument("--revision-once", action="store_true")
    mode.add_argument("--read-back", action="store_true")
    args = parser.parse_args()
    try:
        if (
            args.once
            or args.catalog_once
            or args.reading_once
            or args.preview_once
            or args.revision_once
        ):
            view = once(
                catalog=args.catalog_once,
                reading=args.reading_once,
                preview=args.preview_once,
                revision=args.revision_once,
            )
        else:
            view = replay(export=True)
    except (
        AppError,
        AssertionError,
        HTTPError,
        LookupError,
        OSError,
        RuntimeError,
        SQLAlchemyError,
        ValueError,
    ) as exc:
        if (
            type(exc) is RuntimeError
            and exc.args
            and exc.args[0]
            in (
                "此批次已经使用，请回看记录。",
                "无法核实订阅剩余额度，未调用模型。",
                "拾知已在此数据目录上运行。",
                "未找到已验证的回答。",
            )
        ):
            print(exc.args[0])
        raise SystemExit(
            "核对未通过，保留已有记录。不自动重发，不改用按量服务。"
        ) from None
    print("已复核", len(view.examples), "组问答、逐字引用、重启读回和登录隔离。")
