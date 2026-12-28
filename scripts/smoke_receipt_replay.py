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

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.core.config import Config, Paths
from app.schemas.contracts import Material, Provider, State, Usage
from app.services.agent import unique_keys
from app.services.workspace_proof import SHAPE, Points
from offline_transport import accounts, dispatch, providers

sys.path.insert(0, str(Path(__file__).resolve().parent))

from smoke import PRODUCT, append_record, reserve
from smoke_ingest import Stop, checksum, load_local, require, subscription, valid_model
from smoke_skill_tasks import checked_parts

STAGE = "阶段2-12"
FOLDER = PRODUCT / "backend/tests/fixtures/skill_tasks/receipt_replay"
FLOW = FOLDER / "test-flow.txt"
EVIDENCE = FOLDER / "scratch"
BATCH = "receipt-replay-212-reviewed-2"
OUTPUT = "receipt_replay_result.json"
# Digest of the synthetic predecessor in the offline replay test.
PRIOR_LOG = "d86891e2df6b129766daa665b3b4694ec2b6d41ad42f4c4ca6a7a029affdda20"
FIXTURE = "17d5d5815ced736a8232acb999958d66d01ddb87f88d7525a6d3fdd557677f61"
DOCUMENT = "6f9ab036642858becfffe2fc55d162c979a228f9dec9bd320484a2acd6166398"
SAMPLE = "535791ca0287144314652d866441ba2346b096e13013a445a0f0701aa4cf0632"
TRANSPORT = "a8851df5196f50d684dd3035feb56967d97bee4445634f5ead7c727ee424cd4e"
FORMAT = "47a37812f6cf0dc5910ae12b9672acc6ea1a333909c4d8601b6089acc4c38a97"
EXPECTED = (
    ("P4", "保持收齐"),
    ("P1", "2片"),
    ("P5", "人工核对"),
    ("P3", "5片"),
    ("P2", "没有增加"),
)


def frozen(name, digest):
    path = FOLDER / name
    require(
        path.resolve() == path and path.is_file() and path.stat().st_size <= 20000,
        "未找到本批可信预览或虚构样例。",
    )
    data = path.read_bytes()
    require(sha256(data).hexdigest() == digest, "已审核的虚构样例或预览发生变化。")
    return data.decode("utf-8")


def payload(*, live=False):
    preview = frozen("虚构重传与五问预览.md", DOCUMENT)
    sample = json.loads(frozen("重传五问.json", FIXTURE), object_pairs_hook=unique_keys)
    # Local IDs and state may veto this run. Only the frozen fictional input goes on the wire.
    materials = [Material.model_validate(m) for m in sample["materials"]]
    instruction = sample["instruction"]
    inputs = {
        "instruction": instruction,
        "materials": [m.model_dump(mode="json") for m in materials],
    }
    require(
        inputs == sample
        and checksum(json.dumps(inputs, ensure_ascii=False, separators=(",", ":")))
        == SAMPLE,
        "获准的虚构材料发生变化。",
    )
    data = load_local(FOLDER / "重传回查.json")
    checked_parts(data, materials, live=live)
    system, user = providers.messages(
        providers.SubscriptionBatch("", materials), instruction
    )
    wire = system["content"] + "\n材料数组\n" + user["content"]
    require(
        system == {"role": "system", "content": instruction}
        and user == {"role": "user", "content": user["content"]}
        and checksum(json.dumps(SHAPE, sort_keys=True, separators=(",", ":"))) == FORMAT
        and checksum(wire) == TRANSPORT
        and wire in preview
        and json.dumps(SHAPE) in preview,
        "实际请求、预览或格式不符。",
    )
    return (
        instruction,
        materials,
        checksum(json.dumps(data, sort_keys=True, separators=(",", ":"))),
    )


def checked_points(raw, materials):
    require(isinstance(raw, str) and 0 < len(raw) <= 6500, "响应长度异常。")
    data = json.loads(raw.strip().lstrip("\ufeff"), object_pairs_hook=unique_keys)
    reply = Points.model_validate(data)
    require(reply.model_dump() == data, "响应未原样通过。")
    sources = {m.ref: m.text for m in materials[:5]}
    for n, (point, (ref, expected)) in enumerate(
        zip(reply.points, EXPECTED, strict=True), 1
    ):
        require(
            point.key == f"Q{n}"
            and point.ref == ref
            and point.quote == sources[ref]
            and point.answer == expected,
            "答案、段号或逐字引文不符。",
        )
    return data["points"]


def replay():
    _, materials, selection = payload()
    result = load_local(FOLDER / OUTPUT)
    require(
        type(result) is dict
        and set(result)
        == {
            "stage",
            "batch",
            "sample_digest",
            "selection_digest",
            "document_digest",
            "provider",
            "model",
            "usage",
            "points",
        }
        and type(result["usage"]) is dict
        and "request_id" not in result["usage"],
        "验证回执字段不符。",
    )
    usage = Usage.model_validate(result["usage"])
    require(
        result["stage"] == STAGE
        and result["batch"] == BATCH
        and result["sample_digest"] == SAMPLE
        and result["selection_digest"] == selection
        and result["document_digest"] == DOCUMENT
        and result["provider"] == Provider.CHATGPT
        and valid_model(result["model"])
        and usage.attempted
        and not usage.retries
        and usage.structure == "valid",
        "验证结果与本批不符。",
    )
    checked_points(
        json.dumps({"points": result["points"]}, ensure_ascii=False), materials
    )
    return result


def previous_log():
    prior = EVIDENCE / "冒烟记录.md"
    require(
        prior.is_file()
        and prior.resolve() == prior
        and prior.stat().st_nlink == 1
        and prior.stat().st_size <= 20000
        and sha256(prior.read_bytes()).hexdigest() == PRIOR_LOG,
        "首批成功记录缺失、已变更或已有补验记录，禁止发送。",
    )
    return prior


def check_stage():
    require(
        FLOW.is_file()
        and FLOW.resolve() == FLOW
        and EVIDENCE.is_dir()
        and EVIDENCE.resolve() == EVIDENCE,
        "当前阶段或证据位置不符。",
    )
    prior = previous_log()
    result = FOLDER / OUTPUT
    require(
        not result.exists() and not result.is_symlink(),
        "本次补验已有记录，禁止再次发送。",
    )
    state = FLOW.read_text(encoding="utf-8").splitlines()
    require(
        [s for s in state if s.startswith("阶段=")] == [f"阶段={STAGE}"]
        and [s for s in state if s.startswith("状态=")] == ["状态=自检没过"],
        "当前并非本轮 2-12 待验状态。",
    )
    log = EVIDENCE / "verify-输出.txt"
    require(
        log.is_file()
        and not log.is_symlink()
        and log.stat().st_mtime_ns
        >= max(prior.stat().st_mtime_ns, Path(__file__).stat().st_mtime_ns)
        and all(
            f.stat().st_mtime_ns <= log.stat().st_mtime_ns
            for f in (PRODUCT / "backend/app").rglob("*.py")
        ),
        "须先取得合入后当前版本的本机自检结果。",
    )
    entries = re.findall(
        r"(?m)^是否表第[ \t]*(\d+)[ \t]*项[^：\n]*：[ \t]*(.*)$",
        log.read_text(encoding="utf-8"),
    )
    rows = dict(entries)
    require(
        len(entries) == len(rows) == 6
        and rows.get("3") == "待验（记录早于最近代码改动）"
        and all(
            rows.get(key, "").startswith("通过") for key in ("2", "4", "5", "6", "10")
        ),
        "当前版须先通过其余五项本机自检。",
    )


def preflight(approval):
    # A human decision applies only to the frozen, reviewed document.
    require(approval == DOCUMENT, "缺少对应验证预览的独立授权。")
    approved = payload(live=True)
    check_stage()
    return approved


def check_reservation(area, job, original):
    check_stage()
    marker = area / "smoke" / (BATCH + ".json")
    require(marker.resolve() == marker, "授权批次位置异常。")
    mark = load_local(marker)
    require(
        mark["job"] == job.id
        and mark["provider"] == job.provider.value
        and payload(live=True) == original,
        "批次或内容在验证期间发生变化。",
    )


def once(approval):
    instruction, materials, selection = preflight(approval)
    area = FOLDER / "data"
    area.mkdir(mode=0o700, exist_ok=True)
    require(area.is_dir() and not area.is_symlink(), "授权批次目录不符。")
    job = SimpleNamespace(
        id=uuid.uuid4().hex,
        provider=Provider.CHATGPT,
        model="",
        usage=Usage(),
        state=State.FALLBACK,
        summary=None,
    )
    reserve(area, BATCH, job)
    start = time.monotonic()
    verified = False
    try:
        with tempfile.TemporaryDirectory(prefix="shizhi-receipt-replay-") as d:
            config = Config(Paths(Path(d) / "data", Path(d) / ".env"))
            cfg = config.read()
            job.model = subscription(cfg)

            def guard():
                require(config.read() == cfg, "配置在验证期间发生变化。")
                check_reservation(area, job, (instruction, materials, selection))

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
                "document_digest": DOCUMENT,
                "selection_digest": selection,
                "usage": job.usage.model_dump(exclude={"request_id"}),
                "points": points,
            }
            with (FOLDER / OUTPUT).open("x", encoding="utf-8") as dest:
                dest.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
                dest.flush()
                os.fsync(dest.fileno())
            require(replay() == result, "验证读回不符。")
            job.summary, job.state = points, State.DONE
            verified = True
            return result
    finally:
        if job.usage.attempted:
            if not job.usage.elapsed_ms:
                job.usage.elapsed_ms = int((time.monotonic() - start) * 1000)
            previous_log()
            append_record(
                job,
                verified,
                stage=STAGE,
                evidence=EVIDENCE,
                description="合入补验 · 虚构重传与总数更正 · 五个固定问题",
            )


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("--check", action="store_true")
    actions.add_argument("--read-back", action="store_true")
    actions.add_argument("--once", metavar="CONFIRMED_REPLAY_PREVIEW_DIGEST")
    args = parser.parse_args()
    try:
        if args.check:
            payload(live=True)
            print(
                "本机核对了虚构重传回报、合入后的重启回查、五问与格式，未访问账户、模型或外部服务。"
            )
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
        IndexError,
        AttributeError,
        RecursionError,
        KeyError,
        TypeError,
        RuntimeError,
        OSError,
        subprocess.SubprocessError,
        providers.ProviderError,
    ):
        raise SystemExit("未通过验证。检查本机记录，禁止重发。") from None
