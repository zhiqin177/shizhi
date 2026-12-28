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
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))

import smoke_provenance as first
from smoke_ingest import Stop, checksum, load_local, require, subscription, valid_model

STAGE = first.STAGE
FOLDER = first.FOLDER
FLOW = first.FLOW
EVIDENCE = first.EVIDENCE
BATCH = "provenance-28-correction-1"
OUTPUT = "correction_result.json"
SAMPLE = "ef0ea73014f9868f644aa47e5f44f438d3ebc4fd0a7ee399a7c3ffe2d27a8386"
TRANSPORT = "5a5a7484e07c5fbf5cca0285cf780d998c1e473ec60aec516f3862cb48edadc5"
DOCUMENT = "a009cb4eea1dc141ef10b0a6c594eb65aeadc578debde624cd0a86055571f00d"
FIRST_LOG = "8375f4ed1e8c8f4e59c911620f93affe5c50a0be69c39f29825add7e492b27b0"
EXPECTED = (
    ("P2", "已开放公测"),
    ("P1", "尚未开放公测"),
    ("P4", "5 MW"),
    ("P3", "5 mW"),
    ("P5", "周四下午"),
)


def matches(path, digest):
    return (
        path.is_file()
        and not path.is_symlink()
        and sha256(path.read_bytes()).hexdigest() == digest
    )


def payload():
    require(
        FOLDER.resolve() == FOLDER
        and matches(FOLDER / "补验材料与五问预览.md", DOCUMENT),
        "补验预览缺失或发生变化。",
    )
    preview = load_local(FOLDER / "correction_input.json")
    inputs = preview["inputs"]
    require(
        checksum(json.dumps(inputs, ensure_ascii=False, separators=(",", ":")))
        == preview["sample_digest"]
        == SAMPLE
        and checksum(json.dumps(first.SHAPE, sort_keys=True, separators=(",", ":")))
        == first.FORMAT,
        "补验输入或格式发生变化。",
    )
    materials = [first.Material.model_validate(m) for m in inputs["materials"]]
    instruction = inputs["instruction"]
    system, user = first.providers.messages(
        first.providers.SubscriptionBatch("", materials), instruction
    )
    require(
        len(materials) == 10
        and all(m.category == "public" for m in materials)
        and checksum(system["content"] + "\n材料数组\n" + user["content"]) == TRANSPORT,
        "实际输入与预览不一致。",
    )
    # Neither the observations nor any identifiers are supplied to the provider.
    new, names, grok, orca = load_local(FOLDER / "correction_observations.json")[
        "reads"
    ]
    texts = [m.text for m in materials[:5]]
    require(
        new["surfaces"] == [texts[0]] * 4
        and names["default"] == "unknown"
        and names["selected"]
        == [["supports", "historical"], ["historical", "supports"]]
        and texts[1:4] == [new["independent"], names["first"], names["current"]]
        and {grok["case"], orca["case"]} == {"grok_export", "orca_export"}
        and all(
            r["historical_body"] == "missing"
            and r["points_to_first"] is True
            and r["current_kind"] == "manual"
            and r["manual_text"] == texts[4]
            for r in (grok, orca)
        ),
        "本机出处回读未通过。",
    )
    return instruction, materials


def checked_points(raw, materials):
    require(isinstance(raw, str) and 0 < len(raw) <= 6500, "响应长度异常。")
    data = json.loads(raw.strip().lstrip("\ufeff"), object_pairs_hook=first.unique_keys)
    reply = first.Points.model_validate(data)
    require(reply.model_dump() == data, "响应未原样通过。")
    sources = {m.ref: m.text for m in materials[:5]}
    for n, (point, (ref, expected)) in enumerate(
        zip(reply.points, EXPECTED, strict=True), 1
    ):
        require(
            point.key == f"Q{n}"
            and point.ref == ref
            and point.quote == sources[ref]
            and re.fullmatch(
                re.escape(expected).replace(r"\ ", r" *") + r"[。.]?", point.answer
            ),
            "公测状态、单位、时间、原句或版次不符。",
        )
    return data["points"]


def replay():
    _, materials = payload()
    result = load_local(FOLDER / OUTPUT)
    usage = first.Usage.model_validate(result["usage"])
    require(
        result["stage"] == STAGE
        and result["batch"] == BATCH
        and result["sample_digest"] == SAMPLE
        and result["provider"] == first.Provider.CHATGPT
        and valid_model(result["model"])
        and usage.attempted
        and not usage.retries
        and usage.structure == "valid",
        "补验结果与本批不符。",
    )
    checked_points(
        json.dumps({"points": result["points"]}, ensure_ascii=False), materials
    )
    return result


def check_stage():
    result = FOLDER / OUTPUT
    require(
        FLOW.is_file()
        and not FLOW.is_symlink()
        and EVIDENCE.resolve() == EVIDENCE
        and matches(EVIDENCE / "冒烟记录.md", FIRST_LOG)
        and not result.exists()
        and not result.is_symlink(),
        "上批记录不符或本批已留痕，停止。",
    )
    state = FLOW.read_text(encoding="utf-8").splitlines()
    require(
        f"阶段={STAGE}" in state and "状态=自检没过" in state, "当前不是 2-8 补验状态。"
    )
    log = EVIDENCE / "verify-输出.txt"
    require(log.is_file() and not log.is_symlink(), "尚无可核对的本机自检结果。")
    rows = dict(
        re.findall(
            r"(?m)^是否表第\s*(\d+)\s*项[^：\n]*：[ \t]*(.*)$",
            log.read_text(encoding="utf-8"),
        )
    )
    require(
        rows.get("3") == "待验（记录早于最近代码改动）"
        and all(
            rows.get(key, "").startswith("通过") for key in ("2", "4", "5", "6", "10")
        ),
        "当前版须先通过其余五项本机自检。",
    )


def once(approval):
    # The operator must obtain a new decision on this preview, separate from 14:34.
    require(approval == DOCUMENT, "缺少对应补验预览的独立授权。")
    instruction, materials = payload()
    check_stage()
    area = FOLDER / "data"
    require(area.is_dir() and not area.is_symlink(), "授权批次目录不符。")
    job = SimpleNamespace(
        id=uuid.uuid4().hex,
        provider=first.Provider.CHATGPT,
        model="",
        usage=first.Usage(),
        state=first.State.FALLBACK,
        summary=None,
    )
    first.reserve(area, BATCH, job)
    start = time.monotonic()
    verified = False
    try:
        with tempfile.TemporaryDirectory(prefix="shizhi-review-") as d:
            config = first.Config(first.Paths(Path(d) / "data", Path(d) / ".env"))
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
                    "配置、批次或内容在补验期间发生变化。",
                )

            with first.accounts.guard_dispatch(guard):
                reply = first.dispatch(
                    first.providers.SubscriptionBatch(job.model, materials),
                    cfg,
                    job.usage,
                    instruction=instruction,
                    output_schema=first.SHAPE,
                )
            require(
                job.usage.attempted
                and not job.usage.retries
                and job.usage == reply.usage,
                "未获得有效的单次请求记录。",
            )
            job.usage.structure = "invalid"
            points = checked_points(reply.text, materials)
            guard()
            job.usage.elapsed_ms = int((time.monotonic() - start) * 1000)
            job.usage.structure = "valid"
            result = {
                "batch": BATCH,
                "stage": STAGE,
                "provider": job.provider.value,
                "model": job.model,
                "sample_digest": SAMPLE,
                "usage": job.usage.model_dump(exclude={"request_id"}),
                "points": points,
            }
            with (FOLDER / OUTPUT).open("x", encoding="utf-8") as dest:
                dest.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
                dest.flush()
                os.fsync(dest.fileno())
            require(replay() == result, "补验读回不符。")
            job.summary, job.state = points, first.State.DONE
            verified = True
            return result
    finally:
        if job.usage.attempted:
            if not job.usage.elapsed_ms:
                job.usage.elapsed_ms = int((time.monotonic() - start) * 1000)
            first.append_record(
                job,
                verified,
                stage=STAGE,
                evidence=EVIDENCE,
                description="补改版 · 否定词、版本、单位与本人补写 · 五个固定问题",
            )


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("--check", action="store_true")
    actions.add_argument("--read-back", action="store_true")
    actions.add_argument("--once", metavar="CONFIRMED_CORRECTION_PREVIEW_DIGEST")
    args = parser.parse_args()
    try:
        if args.check:
            payload()
            print("本机核对了五条原句、五问与格式，未访问账户、模型或外部服务。")
            return
        result = replay() if args.read_back else once(args.once)
        print(
            json.dumps(
                {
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
        first.providers.ProviderError,
    ):
        raise SystemExit("未通过补验。检查本机记录，禁止重发。") from None
