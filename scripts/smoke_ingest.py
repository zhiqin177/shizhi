"""Synthetic transport contract tests. No live account checks or external delivery."""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path
from types import SimpleNamespace

# Resolve the sibling backend even when this is the first script imported.
_BACKEND = str(Path(__file__).resolve().parents[1] / "backend")
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)

from app.core.config import ALLOWED_MODEL, Config, Paths, secret_in
from app.schemas.contracts import Material, Provider, State, Usage
from app.services.agent import unique_keys
from app.services.workspace_proof import SHAPE, Points
from offline_transport import accounts, dispatch, providers
from smoke import PRODUCT, append_record, reserve

STAGE = "阶段2-7"
BATCH = "ingest-27-reviewed-1"
FOLDER = PRODUCT / "backend/tests/fixtures/ingest"
EVIDENCE = FOLDER / "scratch"
FLOW = FOLDER / "test-flow.txt"
APPROVED = "a10595890471c182e2ab6c91dd83a94d5b03f9138e9c5dbcfc65869c1b2946c3"
FORMAT = "47a37812f6cf0dc5910ae12b9672acc6ea1a333909c4d8601b6089acc4c38a97"
TRANSPORT = "6cfb40827a1f6ab422a91d50c7c193dae42bec6484b0f32a0255b48159e97fde"
EXPECTED = (
    ("P2", "5 MW"),
    ("P1", "5 mW"),
    ("P3", "3 片"),
    ("P5", "周三上午"),
    ("P4", "48 小时"),
)


class Stop(RuntimeError):
    """Only fixed messages may be shown. Never surface a provider transcript."""


def require(condition, message):
    if not condition:
        raise Stop(message)


def load_local(path):
    require(
        path.is_file() and not path.is_symlink() and path.stat().st_size <= 20000,
        "未找到可信的本地验证文件。",
    )
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_keys)


def checksum(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def payload():
    require(FOLDER.resolve() == FOLDER, "样例目录不安全。")
    file = load_local(FOLDER / "example_preview.json")
    value = file["inputs"]
    encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    require(
        checksum(encoded) == file["sample_digest"] == APPROVED
        and checksum(json.dumps(SHAPE, sort_keys=True, separators=(",", ":")))
        == FORMAT,
        "材料、指令或响应格式与授权范围不符。",
    )
    materials = [Material.model_validate(m) for m in value["materials"]]
    instruction = value["instruction"]
    batch = providers.SubscriptionBatch("", materials)
    system, user = providers.messages(batch, instruction)
    wire = system["content"] + "\n材料数组\n" + user["content"]
    require(
        len(materials) == 10
        and all(m.category == "public" for m in materials)
        and checksum(wire) == TRANSPORT,
        "实际提交的材料与已审预览不符。",
    )
    return instruction, materials


def check_points(raw, materials):
    require(isinstance(raw, str) and 0 < len(raw) <= 6500, "响应长度异常。")
    value = json.loads(raw.strip().lstrip("\ufeff"), object_pairs_hook=unique_keys)
    points = Points.model_validate(value)
    require(points.model_dump() == value, "返回文字或字段未经逐字确认。")
    sources = {m.ref: m.text for m in materials[:5]}
    for n, (row, (ref, answer)) in enumerate(
        zip(points.points, EXPECTED, strict=True), 1
    ):
        pattern = re.escape(answer).replace(r"\ ", r" *") + r"[。.]?"
        require(
            row.key == f"Q{n}"
            and row.ref == ref
            and row.quote == sources[ref]
            and re.fullmatch(pattern, row.answer),
            "问题、原句、时间、数字或单位未通过核对。",
        )
    return value["points"]


def valid_model(model):
    return bool(model and ALLOWED_MODEL.fullmatch(model) and not secret_in(model))


def subscription(cfg):
    require(
        not (
            cfg.api_key
            or cfg.public.enabled
            or cfg.public.has_key
            or cfg.public.metered_allowed
            or cfg.public.chatgpt_model
            or cfg.public.base_url
        ),
        "拒绝自填服务或按量配置。",
    )
    account = accounts.probe("chatgpt")
    require(
        account.provider == "chatgpt"
        and account.state == "available"
        and account.authenticated is True
        and account.windows
        and all(0 <= w.used_percent < 100 for w in account.windows)
        and valid_model(account.model),
        "订阅、剩余额度或模型未能核实，未发送材料。",
    )
    return account.model


def ensure_stage():
    require(
        not FLOW.is_symlink()
        and f"阶段={STAGE}" in FLOW.read_text(encoding="utf-8").splitlines(),
        "当前阶段与本批授权不符。",
    )
    require(EVIDENCE.is_dir() and EVIDENCE.resolve() == EVIDENCE, "证据目录异常。")
    for target in (EVIDENCE / "冒烟记录.md", FOLDER / "real_check.json"):
        require(
            not target.exists() and not target.is_symlink(),
            "本阶段已有验证记录，禁止重发。",
        )


def replay():
    _, materials = payload()
    stored = load_local(FOLDER / "real_check.json")
    usage = Usage.model_validate(stored["usage"])
    require(
        stored["batch"] == BATCH
        and stored["sample_digest"] == APPROVED
        and stored["stage"] == STAGE
        and stored["provider"] == Provider.CHATGPT
        and valid_model(stored["model"])
        and usage.attempted
        and not usage.retries
        and usage.structure == "valid",
        "本地结果与获准批次不符。",
    )
    check_points(
        json.dumps({"points": stored["points"]}, ensure_ascii=False), materials
    )
    return stored


def once():
    instruction, materials = payload()
    ensure_stage()
    area = FOLDER / "data"
    require(not area.is_symlink(), "批次目录不安全。")
    area.mkdir(mode=0o700, exist_ok=True)
    job = SimpleNamespace(
        id=uuid.uuid4().hex,
        model="",
        provider=Provider.CHATGPT,
        usage=Usage(),
        state=State.FALLBACK,
        summary=None,
    )
    # Exclusive creation precedes the account probe. No restart path reopens a batch.
    reserve(area, BATCH, job)
    start = time.monotonic()
    verified = False
    try:
        with tempfile.TemporaryDirectory(prefix="shizhi-ingest-check-") as scratch:
            base = Path(scratch)
            config = Config(Paths(base / "data", base / ".env"))
            cfg = config.read()
            job.model = subscription(cfg)

            def guard():
                ensure_stage()
                mark = load_local(area / "smoke" / (BATCH + ".json"))
                require(
                    mark["job"] == job.id
                    and mark["provider"] == job.provider.value
                    and cfg == config.read()
                    and payload() == (instruction, materials),
                    "验证批次或材料发生变化，已停止。",
                )

            with accounts.guard_dispatch(guard):
                reply = dispatch(
                    providers.SubscriptionBatch(job.model, materials),
                    cfg,
                    job.usage,
                    instruction=instruction,
                    output_schema=SHAPE,
                )
            require(
                job.usage.attempted
                and not job.usage.retries
                and job.usage == reply.usage,
                "没有单次实际调用的有效用量记录。",
            )
            job.usage.structure = "invalid"
            points = check_points(reply.text, materials)
            guard()
            job.usage.structure = "valid"
            job.usage.elapsed_ms = int((time.monotonic() - start) * 1000)
            receipt = {
                "batch": BATCH,
                "stage": STAGE,
                "provider": job.provider.value,
                "model": job.model,
                "sample_digest": APPROVED,
                "usage": job.usage.model_dump(exclude={"request_id"}),
                "points": points,
            }
            # Only the five verified claims and usage measurements are persisted.
            with (FOLDER / "real_check.json").open("x", encoding="utf-8") as out:
                out.write(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
                out.flush()
                os.fsync(out.fileno())
            require(replay() == receipt, "本地读回结果不一致。")
            job.summary = points
            job.state = State.DONE
            verified = True
            return receipt
    finally:
        if job.usage.attempted:
            if not job.usage.elapsed_ms:
                job.usage.elapsed_ms = int((time.monotonic() - start) * 1000)
            append_record(
                job,
                verified,
                stage=STAGE,
                evidence=EVIDENCE,
                description="长资料续收与修订 · 五段虚构材料和五个固定问题",
            )


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--check", action="store_true")
    action.add_argument("--once", action="store_true")
    action.add_argument("--read-back", action="store_true")
    args = parser.parse_args()
    try:
        if args.check:
            payload()
            print("预览、序列化材料与响应格式一致。未核查账户，未调用模型。")
            return
        result = once() if args.once else replay()
        print(
            json.dumps(
                {
                    "mode": "once" if args.once else "read-back",
                    "model": result["model"],
                    "verified": len(result["points"]),
                    "usage": result["usage"],
                },
                ensure_ascii=False,
            )
        )
    except Stop as exc:
        raise SystemExit(str(exc)) from None
    except (
        ValueError,
        KeyError,
        TypeError,
        RuntimeError,
        OSError,
        subprocess.SubprocessError,
        providers.ProviderError,
    ):
        raise SystemExit(
            "验证未通过，请核对本地结果与用量记录。本批禁止重发。"
        ) from None
