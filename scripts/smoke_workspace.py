"""A deliberate, single subscription check of one fictional text and five fixed questions.

This script accepts no project, path, provider, prompt, or free-form input. The trial server has
no route for running it. Replaying a saved result does not inspect the account or use a model.
"""

import argparse
import json
import time
from types import SimpleNamespace

from fastapi.testclient import TestClient
from smoke import PRODUCT, append_record, markdown, reserve
from sqlalchemy import select

from app.api.workspace import COOKIE
from app.core.config import ALLOWED_MODEL, OWNER, secret_in
from app.models.library import now_ms
from app.models.workspace import ExampleRun
from app.repositories import sessions
from app.repositories.owned import writing
from app.schemas.contracts import Provider, State, Usage
from app.schemas.workspace import Board
from app.services import workspace_proof as proof
from app.tools import accounts, providers
from workspace_trial.web import ROOT, application, instance

STAGE = "阶段2-6"
EVIDENCE = PRODUCT / "docs/evidence" / STAGE
COMPARISON = PRODUCT / "docs/阶段文档/阶段2-6问答对照.md"
APPROVED = "635e35d1ad5537ac51d5193c74f3daa872488685529d691f1b30e2dc87920467"
BATCH = "project-26-examples-1"
CATALOG_BATCH = "project-26-catalog-review"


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
        model and ALLOWED_MODEL.fullmatch(model) and not secret_in(model, cfg.api_key, cfg.invite)
    )


def choose_model(cfg):
    require(
        not (cfg.api_key or cfg.public.has_key or cfg.public.enabled or cfg.public.metered_allowed),
        "拒绝按量设置。",
    )
    account = accounts.probe("chatgpt")
    if account.state == "unknown":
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
    return db.scalar(select(ExampleRun).where(ExampleRun.owner_id == OWNER, ExampleRun.batch == batch))


def execute(db, config, job, batch=BATCH):
    require(batch in (BATCH, CATALOG_BATCH), "未批准的验证。")
    cfg = config.read()
    materials = payload()
    with db() as session:
        if batch == CATALOG_BATCH:
            first = saved(session)
            require(first and first.version == APPROVED and first.state == State.DONE, "上一批未通过。")
        require(saved(session, batch) is None, "此批次已经使用，请回看记录。")
    start = time.monotonic()
    job.model = choose_model(cfg)
    with writing(db) as session:
        row = ExampleRun(
            owner_id=OWNER, batch=batch, model=job.model, state=State.RUNNING, version=APPROVED
        )
        session.add(row)
        session.flush()
        job.id = row.id
        reserve(ROOT, batch, job)
    result = []
    try:
        require(cfg == config.read() and materials == payload(), "配置或文章发生变化，已停止。")
        reply = providers.chatgpt(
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
        result = proof.Points.model_validate_json(reply.text.strip().lstrip("\ufeff")).model_dump()[
            "points"
        ]
        require(len(points) == len(result) == 5 and cfg == config.read(), "回答未通过本机复核。")
        job.usage.structure = "valid"
        job.state = State.DONE
        job.summary = points
    finally:
        job.usage.elapsed_ms = int((time.monotonic() - start) * 1000)
        with writing(db) as session:
            record = saved(session, batch)
            require(
                record and record.id == job.id and record.state == State.RUNNING, "任务状态已变化。"
            )
            record.usage = job.usage.model_dump()
            record.result = result if job.state == State.DONE else []
            record.state = job.state
            record.ended_at = now_ms()


def replay(expected=None):
    payload()
    # With no current-product producer even an accidental current refresh is impossible.
    with TestClient(
        application(None, ROOT), base_url="http://127.0.0.1:8477", client=("127.0.0.1", 48213)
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
                    ExampleRun.batch.in_((BATCH, CATALOG_BATCH)),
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
            points = proof.inspect(json.dumps({"points": row.result}, ensure_ascii=False), cfg)
            if expected:
                require(
                    row.id == expected.id
                    and row.model == expected.model
                    and usage == expected.usage
                    and points == expected.summary,
                    "重启后恢复的结果有变化。",
                )
            require(not proof.public_samples(db, "different-owner")[1], "问答归属未隔离。")
        target = "/api/v1/workspace/state"
        require(c.get(target, params={"mode": "example"}).status_code == 401, "匿名请求未隔离。")
        c.cookies.set(COOKIE, sessions.login(state.db, cfg.invite, cfg.invite))
        raw = c.get(target, params={"mode": "example"})
        require(raw.status_code == 200, "问答读取失败。")
        view = Board.model_validate(raw.json())
        require(view.examples == points and view.model == row.model, "演练页面与真实回答不符。")
        return view


def compare(view, catalog=False):
    lines = [
        "# 项目核对 · 虚构文章的五道题",
        "",
        "同一篇虚构短文，现有 ChatGPT 订阅一次回答。原句由脚本逐字对照。本人可按「直接用 / 需修改 / 不可用」逐项打分，空白表示尚未打分。",
        "",
        "| 问题 | 模型回答 | 依据原句 | 本人评分 |",
        "| --- | --- | --- | --- |",
    ]
    for p in view.examples:
        lines.append(f"| {markdown(p.question)} | {markdown(p.answer)} | {markdown(p.quote)} |  |")
    content = "\n".join(lines) + "\n"
    target = COMPARISON.with_name("阶段2-6清单复核问答对照.md") if catalog else COMPARISON
    if not target.exists():
        with target.open("x", encoding="utf8") as f:
            f.write(content)


def once(*, catalog=False):
    job = SimpleNamespace(
        provider=Provider.CHATGPT, model="", id="", usage=Usage(), state=State.FALLBACK, summary=None
    )
    verified = False
    try:
        with instance(ROOT) as (config, db):
            execute(db, config, job, CATALOG_BATCH if catalog else BATCH)
        view = replay(job)
        verified = True
        compare(view, catalog=catalog)
    finally:
        if job.usage.attempted:
            append_record(
                job,
                verified,
                stage=STAGE,
                evidence=EVIDENCE,
                description=("清单修订后复核" if catalog else "项目核对") + " · 虚构文章与五个固定问题",
            )
        elif not verified:
            print("本轮未进入模型请求，未生成冒烟记录。")
    return view


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--once", action="store_true")
    mode.add_argument("--catalog-once", action="store_true")
    mode.add_argument("--read-back", action="store_true")
    args = parser.parse_args()
    try:
        if args.once or args.catalog_once:
            view = once(catalog=args.catalog_once)
        else:
            view = replay()
            compare(view)
    except Exception as exc:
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
        raise SystemExit("核对未通过，保留已有记录。不自动重发，不改用按量服务。") from None
    print("已复核", len(view.examples), "组问答、逐字引用、重启读回和登录隔离。")
