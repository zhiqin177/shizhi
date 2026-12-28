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
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.core.config import Config, Paths
from app.schemas.contracts import Material, Provider, State, Usage
from app.services.agent import unique_keys
from app.services.workspace_proof import SHAPE, Points
from offline_transport import accounts, application, dispatch, providers
from smoke import PRODUCT, append_record, reserve
from smoke_ingest import Stop, checksum, load_local, require, subscription, valid_model

STAGE = "阶段2-10"
FOLDER = PRODUCT / "backend/tests/fixtures/topics"
FLOW = FOLDER / "test-flow.txt"
EVIDENCE = FOLDER / "scratch"
BATCH = "topics-210-reviewed-1"
OUTPUT = "topics_result.json"
FIXTURE = "95f0ea5b486ee49f226ad09ac7d159add6d3d0783888a41e7dbd49833ca4e0d1"
DOCUMENT = "f5ad7b64eed5ccdee5ba22b21ffa1e9c4eafa06afbf35d52b9e5763b7dde82b5"
SAMPLE = "13ceb06a2e41281c55f71d99e344416942f0ba07cefedb4864377f9eba554a46"
TRANSPORT = "ec52b151b9e34964c792efca89f150854e502edc7cc605249b61620c9969f6d3"
FORMAT = "47a37812f6cf0dc5910ae12b9672acc6ea1a333909c4d8601b6089acc4c38a97"
EXPECTED = (("P3", "2篇"), ("P5", "3处"), ("P1", "1份"), ("P4", "4次"), ("P2", "5片"))
DEPTHS = ("对比选型", "样例验证", "验收与回退验证", "样例验证", "验收与回退验证")


def frozen(name, digest):
    path = FOLDER / name
    require(
        path.resolve() == path and path.is_file() and path.stat().st_size <= 20000,
        "未找到本批可信预览或虚构样例。",
    )
    data = path.read_bytes()
    require(sha256(data).hexdigest() == digest, "已审核的虚构样例或预览发生变化。")
    return data.decode("utf-8")


def identifier(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{32}", value) is not None


def current(row):
    return identifier(row["id"]) and type(row["version"]) is int and row["version"] > 0


def checked_reports(data, cases, *, live):
    signature = data["signature"]["app"]
    require(
        isinstance(signature, str) and re.fullmatch("[0-9a-f]{64}", signature),
        "未找到可核对的应用签名。",
    )
    if live:
        require(signature == application(), "本机选题与当前应用版本不符。")
    verified, projects = data["verified"], data["projects"]
    require(
        isinstance(verified, list)
        and len(verified) == 5
        and all(v is True for v in verified)
        and isinstance(projects, list)
        and len(projects) == 5,
        "须先完成五个在研项目和逐段回查。",
    )
    quotes = []
    project_ids, entry_ids, edition_ids = set(), set(), set()
    for project, case, depth in zip(projects, cases, DEPTHS, strict=True):
        require(
            current(project)
            and all(
                project[k] == case[k] for k in ("name", "stage", "next_step", "risk")
            )
            and isinstance(project["topics"], list)
            and len(project["topics"]) == 1,
            "选题对应的项目、已采纳进度或主题数不符。",
        )
        topic = project["topics"][0]
        require(
            topic["key"] == case["key"]
            and topic["depth"] == depth
            and all(
                isinstance(topic[k], str) and topic[k].strip()
                for k in ("technology", "question", "gap", "reason")
            )
            and isinstance(topic["fields"], list)
            and "next_step" in topic["fields"]
            and isinstance(topic["missing"], list)
            and topic["missing"]
            and all(isinstance(x, str) and x.strip() for x in topic["missing"])
            and isinstance(topic["materials"], list)
            and len(topic["materials"]) == 1,
            "主题、依据、研究深度或资料数量不符。",
        )
        ref = topic["materials"][0]
        require(
            current(ref)
            and identifier(ref["edition_id"])
            and isinstance(ref["title"], str)
            and ref["title"].strip()
            and ref["kind"] == "original"
            and ref["quote"] == case["report"]
            and type(ref["start"]) is int
            and ref["start"] == 0
            and type(ref["end"]) is int
            and ref["end"] == len(ref["quote"]),
            "报告原文、定位或版本不符。",
        )
        project_ids.add(project["id"])
        entry_ids.add(ref["id"])
        edition_ids.add(ref["edition_id"])
        quotes.append(ref["quote"])
    require(
        len(project_ids) == len(entry_ids) == len(edition_ids) == 5,
        "项目或原文标识重复。",
    )
    return quotes


def payload(*, live=False):
    preview = frozen("虚构材料与五问预览.md", DOCUMENT)
    sample = json.loads(frozen("选题五问.json", FIXTURE), object_pairs_hook=unique_keys)
    cases = sample["cases"]
    data = load_local(FOLDER / "选题回查.json")
    quotes = checked_reports(data, cases, live=live)
    # Project fields and local reference metadata can veto this batch but never enter it.
    materials = [
        Material(ref=f"P{i}", category="public", text=quotes[n - 1])
        for i, n in enumerate(sample["order"], 1)
    ]
    materials.extend(
        Material(ref=f"Q{i}", category="public", text=c["question"])
        for i, c in enumerate(cases, 1)
    )
    instruction = sample["instruction"]
    inputs = {
        "instruction": instruction,
        "materials": [m.model_dump(mode="json") for m in materials],
    }
    system, user = providers.messages(
        providers.SubscriptionBatch("", materials), instruction
    )
    wire = system["content"] + "\n材料数组\n" + user["content"]
    require(
        checksum(json.dumps(inputs, ensure_ascii=False, separators=(",", ":")))
        == SAMPLE
        and checksum(json.dumps(SHAPE, sort_keys=True, separators=(",", ":"))) == FORMAT
        and checksum(wire) == TRANSPORT
        and wire in preview,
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


def check_stage():
    require(
        FLOW.is_file()
        and FLOW.resolve() == FLOW
        and EVIDENCE.is_dir()
        and EVIDENCE.resolve() == EVIDENCE,
        "当前阶段或证据位置不符。",
    )
    for path in (EVIDENCE / "冒烟记录.md", FOLDER / OUTPUT):
        require(
            not path.exists() and not path.is_symlink(), "本批已有记录，禁止再次发送。"
        )
    state = FLOW.read_text(encoding="utf-8").splitlines()
    require(
        [s for s in state if s.startswith("阶段=")] == [f"阶段={STAGE}"]
        and [s for s in state if s.startswith("状态=")] == ["状态=自检没过"],
        "当前并非本轮 2-10 待验状态。",
    )
    log = EVIDENCE / "verify-输出.txt"
    require(log.is_file() and not log.is_symlink(), "尚无可核对的本机自检结果。")
    entries = re.findall(
        r"(?m)^是否表第[ \t]*(\d+)[ \t]*项[^：\n]*：[ \t]*(.*)$",
        log.read_text(encoding="utf-8"),
    )
    rows = dict(entries)
    require(
        len(entries) == len(rows)
        and rows.get("3") == "待验（缺冒烟记录）"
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
        with tempfile.TemporaryDirectory(prefix="shizhi-topics-") as d:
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
            append_record(
                job,
                verified,
                stage=STAGE,
                evidence=EVIDENCE,
                description="在研项目选题 · 本机逐段回查 · 五个固定问题",
            )


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("--check", action="store_true")
    actions.add_argument("--read-back", action="store_true")
    actions.add_argument("--once", metavar="CONFIRMED_TOPICS_PREVIEW_DIGEST")
    args = parser.parse_args()
    try:
        if args.check:
            payload(live=True)
            print(
                "本机核对了五个虚构项目、五条报告原句、五问与格式，未访问账户、模型或外部服务。"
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
