"""Synthetic transport contract tests. No live account checks or external delivery."""

import argparse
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

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.core.config import Config, Paths
from app.schemas.contracts import Material, Provider, State, Usage
from app.services.agent import unique_keys
from app.services.workspace_proof import SHAPE, Points
from offline_transport import accounts, dispatch, providers

sys.path.insert(0, str(Path(__file__).resolve().parent))

from smoke import PRODUCT, append_record, reserve
from smoke_ingest import Stop, checksum, load_local, require, subscription, valid_model

STAGE = "阶段2-8"
BATCH = "provenance-28-reviewed-1"
FOLDER = PRODUCT / "backend/tests/fixtures/provenance"
EVIDENCE = FOLDER / "scratch"
FLOW = FOLDER / "test-flow.txt"
SAMPLE = "365b83d1b7f8992ece0e532555474205f6668856a1fb319121620bb6089e1d26"
FORMAT = "47a37812f6cf0dc5910ae12b9672acc6ea1a333909c4d8601b6089acc4c38a97"
TRANSPORT = "4cace09f3bfa4b843ba8a1575cca146ffe83eecd05fef58a7c92aada2f8a075a"
EXPECTED = (
    ("P2", "5 MW"),
    ("P1", "5 mW"),
    ("P4", "4 台"),
    ("P5", "48 小时"),
    ("P3", "周四下午"),
)


def payload():
    require(FOLDER.resolve() == FOLDER, "预览目录不安全。")
    preview = load_local(FOLDER / "example_preview.json")
    value = preview["inputs"]
    serialized = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    require(
        checksum(serialized) == preview["sample_digest"] == SAMPLE
        and checksum(json.dumps(SHAPE, sort_keys=True, separators=(",", ":")))
        == FORMAT,
        "核对材料或响应格式发生变化，已停止。",
    )
    materials = [Material.model_validate(m) for m in value["materials"]]
    system, user = providers.messages(
        providers.SubscriptionBatch("", materials), value["instruction"]
    )
    require(
        len(materials) == 10
        and all(m.category == "public" for m in materials)
        and checksum(system["content"] + "\n材料数组\n" + user["content"]) == TRANSPORT,
        "实际请求与预览不一致。",
    )
    return value["instruction"], materials


def checked_points(raw, materials):
    require(isinstance(raw, str) and 0 < len(raw) <= 6500, "响应长度不在预期范围。")
    data = json.loads(raw.strip().lstrip("\ufeff"), object_pairs_hook=unique_keys)
    response = Points.model_validate(data)
    require(response.model_dump() == data, "原样响应未通过结构检查。")
    refs = {m.ref: m.text for m in materials[:5]}
    for i, (row, (ref, answer)) in enumerate(
        zip(response.points, EXPECTED, strict=True), 1
    ):
        require(
            row.key == f"Q{i}"
            and row.ref == ref
            and row.quote == refs[ref]
            and re.fullmatch(
                re.escape(answer).replace(r"\ ", r" *") + r"[。.]?", row.answer
            ),
            "原句、版本、数字、单位或时间有误。",
        )
    return data["points"]


def replay():
    _, materials = payload()
    result = load_local(FOLDER / "real_check.json")
    usage = Usage.model_validate(result["usage"])
    require(
        result["batch"] == BATCH
        and result["stage"] == STAGE
        and result["sample_digest"] == SAMPLE
        and result["provider"] == Provider.CHATGPT
        and valid_model(result["model"])
        and usage.attempted
        and not usage.retries
        and usage.structure == "valid",
        "本地验证结果不属于本批次。",
    )
    checked_points(
        json.dumps({"points": result["points"]}, ensure_ascii=False), materials
    )
    return result


def check_stage():
    require(
        not FLOW.is_symlink()
        and f"阶段={STAGE}" in FLOW.read_text(encoding="utf-8").splitlines(),
        "阶段与这批材料不符。",
    )
    require(EVIDENCE.is_dir() and EVIDENCE.resolve() == EVIDENCE, "证据目录异常。")
    for path in (EVIDENCE / "冒烟记录.md", FOLDER / "real_check.json"):
        require(
            not path.exists() and not path.is_symlink(),
            "已有本阶段验证记录，禁止重发。",
        )


def once(confirmed):
    # An operator must separately obtain the owner's approval for this precise preview.
    require(confirmed == SAMPLE, "缺少本次预览的明确确认。")
    instruction, materials = payload()
    check_stage()
    area = FOLDER / "data"
    require(not area.is_symlink(), "批次目录异常。")
    area.mkdir(mode=0o700, exist_ok=True)
    job = SimpleNamespace(
        id=uuid.uuid4().hex,
        provider=Provider.CHATGPT,
        model="",
        usage=Usage(),
        state=State.FALLBACK,
        summary=None,
    )
    # Never reopen an attempt, including after quota checks, interruptions or timeouts.
    reserve(area, BATCH, job)
    start = time.monotonic()
    verified = False
    try:
        with tempfile.TemporaryDirectory(prefix="shizhi-proof-") as tmp:
            config = Config(Paths(Path(tmp) / "data", Path(tmp) / ".env"))
            cfg = config.read()
            job.model = subscription(cfg)

            def guard():
                check_stage()
                mark = load_local(area / "smoke" / (BATCH + ".json"))
                require(
                    mark["job"] == job.id
                    and mark["provider"] == job.provider.value
                    and config.read() == cfg
                    and payload() == (instruction, materials),
                    "批次、请求或配置发生变化，已停止。",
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
                "缺少单次实际请求记录。",
            )
            job.usage.structure = "invalid"
            points = checked_points(reply.text, materials)
            guard()
            job.usage.structure = "valid"
            job.usage.elapsed_ms = int((time.monotonic() - start) * 1000)
            result = {
                "batch": BATCH,
                "stage": STAGE,
                "provider": job.provider.value,
                "model": job.model,
                "sample_digest": SAMPLE,
                "usage": job.usage.model_dump(exclude={"request_id"}),
                "points": points,
            }
            with (FOLDER / "real_check.json").open("x", encoding="utf-8") as file:
                file.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
                file.flush()
                os.fsync(file.fileno())
            require(replay() == result, "读取本地验证结果失败。")
            job.summary, job.state = points, State.DONE
            verified = True
            return result
    finally:
        if job.usage.attempted:
            if not job.usage.elapsed_ms:
                job.usage.elapsed_ms = int((time.monotonic() - start) * 1000)
            append_record(
                job,
                verified,
                stage=STAGE,
                evidence=EVIDENCE,
                description="有效版本与出处对应 · 五段虚构材料和五个固定问题",
            )


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--check", action="store_true")
    action.add_argument("--read-back", action="store_true")
    action.add_argument("--once", metavar="CONFIRMED_PREVIEW_DIGEST")
    args = parser.parse_args()
    try:
        if args.check:
            payload()
            print(
                "已离线核对五段虚构材料、五个问题、指令与响应格式，未查询账户或调用模型。"
            )
            return
        result = replay() if args.read_back else once(args.once)
        print(
            json.dumps(
                {
                    "mode": "read-back" if args.read_back else "once",
                    "model": result["model"],
                    "verified": len(result["points"]),
                    "usage": result["usage"],
                }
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
            "本批未通过核对，禁止重发。请查阅本机结果和用量记录。"
        ) from None
