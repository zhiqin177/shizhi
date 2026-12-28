"""One separately approved, real summary using only the five synthetic 2-1 materials."""

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from httpx import HTTPError
from sqlalchemy.exc import SQLAlchemyError

PRODUCT = Path(__file__).resolve().parents[1]
BACKEND = PRODUCT / "backend"
sys.path.insert(0, str(BACKEND))
from app.core.config import Config, Paths, secret_in
from app.core.errors import AppError
from app.main import create_app
from app.schemas.contracts import JobView, Provider, State
from app.services.permissions import HIDDEN, UNSAFE

STAGE = "阶段2-1"
EVIDENCE = PRODUCT / "docs" / "evidence" / STAGE
CLOCK = ZoneInfo("Asia/Shanghai")
PROVIDERS = {
    "chatgpt": "ChatGPT 订阅",
    "deepseek": "DeepSeek Harness",
    "api": "自填兼容 API",
}
REFS = ["N1", "N2", "R1", "P1", "P2"]
PREFIX = "/api/v1/"
NAMES = {
    "N1": "发布说明",
    "N2": "独立测试",
    "R1": "研究建议",
    "P1": "项目期限",
    "P2": "待定日期",
}


def now():
    return datetime.now(CLOCK).strftime("%Y-%m-%d %H:%M:%S")


def local_service():
    # Run the actual app and its lifespan over local ASGI. There is no replaceable
    # network login target, mock model, fixture database or injected client.
    return TestClient(
        create_app(),
        base_url="http://127.0.0.1:8421",
        client=("127.0.0.1", 41002),
        headers={"X-Shizhi-Action": "1"},
    )


def request(client, method, path, body=None):
    kwargs = {} if method == "GET" else {"json": body or {}}
    response = client.request(method, PREFIX + path, **kwargs)
    if response.status_code not in (200, 201, 202):
        raise RuntimeError("local service rejected the operation")
    return response.json()


def validate_preview(job, provider, settings):
    if (
        job.provider != provider
        or job.purpose != "summary"
        or job.state != State.WAITING
        or not job.can_confirm
        or not job.model
        or not job.revision
        or job.error
    ):
        raise SystemExit("服务或本机授权未就绪，已停止。没有确认模型请求。")
    if [x.ref for x in job.materials] != REFS or len(job.skipped) != 3:
        raise SystemExit("虚构样本范围变化，停止。")
    if [m.category.value for m in job.materials] != [
        "public",
        "public",
        "research",
        "project",
        "project",
    ]:
        raise SystemExit("虚构样本类型变化，停止。")
    for item in job.materials:
        if (
            UNSAFE.search(item.text)
            or any(word in item.text for word in HIDDEN)
            or secret_in(item.text, settings.invite, settings.api_key)
        ):
            raise SystemExit("虚构材料未通过复核，停止。")
    if provider == "chatgpt" and job.target != "ChatGPT · Codex":
        raise SystemExit("发送目标发生变化，停止。")


def reserve(data, approval, job):
    folder = data / "smoke"
    folder.mkdir(mode=0o700, exist_ok=True)
    if folder.is_symlink() or not re.fullmatch(r"[a-z0-9-]{4,50}", approval):
        raise SystemExit("授权批次无效。")
    filename = folder / (approval + ".json")
    try:
        with filename.open("x", encoding="utf-8") as file:
            file.write(
                json.dumps(
                    {"job": job.id, "provider": job.provider.value, "time": now()}
                )
            )
            file.flush()
            os.fsync(file.fileno())
    except FileExistsError:
        raise SystemExit(
            "这一批次已用过，拒绝重发。请在最近记录中查看原结果。"
        ) from None


def measurement(value):
    return "-" if value is None else str(value)


def seconds(value):
    return "-" if value is None else f"{value / 1000:.3f}s"


def append_record(
    job, verified, *, stage=STAGE, evidence=None, description="虚构材料摘要"
):
    if not job.usage.attempted:
        raise SystemExit("未进入真实模型请求，保留待验，不写冒烟记录。")
    folder = EVIDENCE if evidence is None else evidence
    destination = folder / "冒烟记录.md"
    folder.mkdir(exist_ok=True, parents=True)
    usage = job.usage
    timestamp = now()
    vendor = PROVIDERS[job.provider.value]
    name = f"{vendor} / {job.model}"
    passed = (
        verified
        and job.state == State.DONE
        and job.summary
        and usage.structure in ("valid", "omissions")
    )
    outcome = (
        ("通过" if usage.structure == "valid" else "瑕疵待打分") if passed else "失败"
    )
    verdict = {
        "invalid": "不合规",
        "unchecked": "未取得有效结构",
        "valid": "重试后合规" if usage.retries else "首测合规",
        "omissions": "结构合规，数量或覆盖有出入",
    }[usage.structure]
    route = f"{description} · {name}"
    fields = [
        timestamp,
        route,
        measurement(usage.request_id),
        measurement(usage.input_tokens),
        measurement(usage.output_tokens),
        seconds(usage.first_ms),
        seconds(usage.elapsed_ms),
        verdict,
        str(usage.retries),
        outcome,
    ]
    header = f"""# 冒烟记录（冒烟脚本自动写入，不得手填）
- 产品：拾知
- 阶段：{stage}
- 模型：{name}
- 写入时间：{timestamp}
- 时间采用上海时区，未返回的请求 ID、用量或首字耗时以短横线表示。总耗时含账号复核。ChatGPT 使用已获准的订阅额度，未购买附加额度。按量服务仅在另行批准后运行，金额以服务账单为准。

| 时间 | 链路 | 请求 ID | 输入 token | 输出 token | 首字耗时 | 总耗时 | 结构校验 | 重试次数 | 结果 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
"""
    if destination.is_symlink():
        raise RuntimeError("unsafe evidence path")
    with destination.open("a", encoding="utf-8") as file:
        if file.tell() == 0:
            file.write(header)
        file.write("| " + " | ".join(fields) + " |\n")
        file.flush()
        os.fsync(file.fileno())
    return bool(passed)


def markdown(value):
    return (
        value.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace("|", "\\|")
        .replace("\n", " ")
        .replace("[", "\\[")
        .replace("]", "\\]")
    )


def save_examples(job):
    stamp = datetime.fromtimestamp(job.created_at / 1000, CLOCK).strftime(
        "%Y%m%d-%H%M%S"
    )
    path = PRODUCT / "docs" / "阶段文档" / f"{STAGE}样例打分-{stamp}.md"
    lines = [
        "# 拾知 · 首轮摘要打分",
        "",
        f"本次使用 {PROVIDERS[job.provider.value]} 的 {job.model}。输入是 5 条预置虚构材料，以下摘要来自真实模型。仅验证当前路径，未接入私人资料。",
        "",
        f"结构校验结果为 {job.usage.structure}。返回 {len(job.summary.items)} 条，调用重试 {job.usage.retries} 次。技术检查不代替本人评分。",
        "",
        "每行按事实、引用、表达、越界四项打分。3 分可直接使用，2 分需要小改，1 分不可接受。请指出任何不能接受的行。越界一项以保留限制、没有猜测为 3 分。",
        "",
        "| 编号 | 脱敏输入 | 模型实际输出及引用 | 事实 | 引用 | 表达 | 越界 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for m in job.materials:
        outputs = [
            markdown(point.text) + " （" + "、".join(point.refs) + "）"
            for point in job.summary.items
            if m.ref in point.refs
        ]
        lines.append(
            f"| {m.ref} · {NAMES[m.ref]} | {markdown(m.text)} | {' / '.join(outputs) or '无对应输出'} |  |  |  |  |"
        )
    lines += [
        "",
        "评分前不设自动通过分数。请特别核对 20 条中 3 条有误、研究建议的两个指标、两天内及期限未定等限定条件。",
    ]
    with path.open("x", encoding="utf-8") as file:
        file.write("\n".join(lines) + "\n")
    print("真实样例已写入", path.name)


def run(provider, approval, accept_metered):
    if "SHIZHI_INSTANCE_DIR" in os.environ:
        raise SystemExit("真实冒烟不接受临时实例或其他数据目录。")
    if (provider != Provider.CHATGPT) != accept_metered:
        raise SystemExit("按量服务需要单独确认。ChatGPT 订阅验证禁止按量授权。")
    settings = Config(Paths.local()).read()
    if accept_metered and not settings.public.metered_allowed:
        raise SystemExit("按量入口已锁定，未发送。")
    if provider == Provider.API and not settings.public.enabled:
        raise SystemExit("尚无启用的自填 API，未发送。")
    if (Paths.local().data / "smoke" / (approval + ".json")).exists():
        raise SystemExit("这一批次已用过，拒绝重发。")
    with local_service() as client:
        request(client, "POST", "session", {"invite_code": settings.invite})
        if provider != Provider.API:
            accounts = request(client, "POST", "providers/check")
            expected = "available" if provider == Provider.CHATGPT else "metered"
            if accounts[provider.value]["state"] != expected:
                raise SystemExit("未能确认可用额度，未发送。")
        job = JobView.model_validate(
            request(
                client,
                "POST",
                "jobs",
                {
                    "provider": provider.value,
                    "categories": ["public", "research", "project"],
                    "label": "虚构材料验证",
                },
            )
        )
        validate_preview(job, provider, settings)
        reserve(Paths.local().data, approval, job)
        path = "jobs/" + job.id
        request(
            client,
            "POST",
            path + "/confirm",
            {
                "confirm": True,
                "revision": job.revision,
                "accept_metered": accept_metered,
            },
        )
        deadline = time.monotonic() + settings.timeout + 50
        while time.monotonic() < deadline:
            result = JobView.model_validate(request(client, "GET", path))
            if result.state not in (State.RUNNING, State.QUEUED):
                break
            time.sleep(0.25)
        else:
            raise SystemExit("等待超时。先核对本机任务，禁止重发。")
        request(client, "DELETE", "session")
    verified = False
    try:
        with local_service() as restarted:
            request(restarted, "POST", "session", {"invite_code": settings.invite})
            stored = JobView.model_validate(request(restarted, "GET", path))
            visible = any(
                item["id"] == result.id
                for item in request(restarted, "GET", "jobs")["jobs"]
            )
            verified = (
                result == stored and stored.materials == job.materials and visible
            )
            request(restarted, "DELETE", "session")
    finally:
        passed = append_record(result, verified)
    if not passed:
        print(
            "未通过，已停止。",
            result.error.code if result.error else "持久化或校验失败",
        )
        return 1
    print(
        "完成单次请求与重启读回。",
        len(result.summary.items),
        "条。结构",
        result.usage.structure,
    )
    save_examples(result)
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", required=True, choices=list(PROVIDERS))
    parser.add_argument(
        "--confirm-once",
        required=True,
        action="store_true",
        help="本人已单独同意本次真实调用",
    )
    parser.add_argument(
        "--approval", required=True, help="本次授权的唯一非私密批次名，如日期加用途"
    )
    parser.add_argument(
        "--accept-metered", action="store_true", help="仅另获费用授权的按量渠道使用"
    )
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9-]{4,50}", args.approval):
        parser.error("请使用 4 至 50 位小写字母、数字或连字符作为批次名")
    try:
        return run(Provider(args.provider), args.approval, args.accept_metered)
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
        print("验证已停止，未自动重发。请核对本机状态及记录。", type(exc).__name__)
        return 1
