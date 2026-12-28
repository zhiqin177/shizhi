"""Offline regression helpers for single-use, synthetic batches."""

import json
import os
import re
import sqlite3
import sys
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

# Resolve the sibling backend even when this is the first script imported.
_BACKEND = str(Path(__file__).resolve().parents[1] / "backend")
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)

from app.core.config import OWNER, Paths
from app.schemas.contracts import JobView, Provider, State
from app.tools.providers import messages
from smoke import PRODUCT, reserve

__all__ = [
    "SampleBatch",
    "confirm_new_batch",
    "fixed",
    "locations",
    "reserve",
    "stopped_before_dispatch",
]


@dataclass(frozen=True)
class SampleBatch:
    stage: str
    name: str
    description: str
    prefix: str = ""

    @property
    def evidence(self):
        return PRODUCT / "docs/evidence" / self.stage


OPERATIONS = SampleBatch(
    "阶段3-2", "operations-3-2", "正式电脑 · 核对三类材料与五条引用"
)
RELEASE = SampleBatch(
    "阶段3-4", "release-3-4", "正式独立构建 · 核对三类虚构材料与五条引用"
)
NATIVE = SampleBatch("阶段3-5", "native-3-5", "本机来源兼容 · 仅核对五条固定虚构材料")
DISCOVERY = SampleBatch(
    "阶段3-6", "discovery-3-6", "本机应用发现 · 仅核对五条固定虚构材料"
)
DESKTOP = SampleBatch(
    "阶段3-7", "desktop-3-7", "双击启动与扫描许可 · 仅核对五条固定虚构材料"
)
ICONS = SampleBatch(
    "阶段3-6", "app-icons-3-6", "应用图标更新 · 仅核对五条固定虚构材料", "图标更新"
)
SCAN_DEFAULTS = SampleBatch(
    "阶段3-7",
    "scan-defaults-3-7",
    "扫描范围预选更新 · 仅核对五条固定虚构材料",
    "范围预选",
)
INTERACTION = SampleBatch(
    "阶段3-8", "interaction-3-8", "双端交互 · 仅核对五条固定虚构材料"
)
ACCOUNT_RESULT = SampleBatch(
    "阶段3-8", "account-result-3-8", "双端交互与账号核验提示 · 仅核对五条固定虚构材料"
)
FOLLOWUPS = {ICONS: DISCOVERY, SCAN_DEFAULTS: DESKTOP}


APPROVED = {
    "N1": ("public", "官方称澄音 2.0 增加流式转写，尚未给出嘈杂环境测试。"),
    "N2": (
        "public",
        "第三方在地铁噪声样本中测试 20 条短句，澄音 2.0 有 3 条人名识别错误，不能外推到长会话。",
    ),
    "R1": ("research", "建议固定设备和网络，对比首字延迟中位数与第 95 百分位数。"),
    "P1": (
        "project",
        "项目 P1 处于测试验收阶段，需在 2 天内完成。下一步要复核在弱网下的首字延迟。",
    ),
    "P2": (
        "project",
        "项目 P2 处于需求调研阶段，期限未定。下一步要整理访谈提纲，补充无障碍使用问题。",
    ),
}
CATEGORIES = ["public", "research", "project"]


def fixed(job):
    expected = [
        {"ref": key, "category": cat, "text": text}
        for key, (cat, text) in APPROVED.items()
    ]
    return (
        job.purpose == "summary"
        and job.categories == CATEGORIES
        and [m.model_dump(mode="json") for m in job.materials] == expected
        and json.loads(messages(job)[1]["content"]) == expected
        and len(job.skipped) == 3
    )


def locations(batch=OPERATIONS):
    if "SHIZHI_INSTANCE_DIR" in os.environ:
        raise SystemExit("请使用独立的验证库。")
    data = Paths.local().data
    root = data / ("check-" + batch.name)
    paths = Paths(root / "data", root / ".env")
    marker = data / "smoke" / (batch.name + "-once.json")
    if any(
        p.is_symlink()
        for p in (
            data,
            root,
            paths.data,
            paths.env,
            marker.parent,
            marker,
            batch.evidence,
        )
    ):
        raise SystemExit("检查目录异常，未启动。")
    return data, root, paths, marker


def stopped_before_dispatch():
    """The first reservation remains locked forever. Only a terminal account
    preflight, before the provider can start a turn, qualifies for this UI check.
    Unknown outcomes, missing evidence and attempted requests fail closed."""
    _, _, paths, marker = locations(INTERACTION)
    db = paths.data / "shizhi.sqlite3"
    if not marker.is_file() or db.is_symlink() or not db.is_file():
        return False
    try:
        receipt = json.loads(marker.read_text(encoding="utf-8"))
        with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
            rows = conn.execute(
                "SELECT id, owner_id, state, payload FROM jobs LIMIT 2"
            ).fetchall()
        if len(rows) != 1:
            return False
        uid, owner, state, payload = rows[0]
        raw = json.loads(payload)
        if not isinstance(receipt, dict) or not isinstance(raw, dict):
            return False
        job = JobView.model_validate(raw)
        usage = job.usage
        return bool(
            receipt.get("job") == uid == job.id
            and re.fullmatch("[a-f0-9]{32}", uid)
            and receipt.get("provider") == job.provider == Provider.CHATGPT
            and job.target == "ChatGPT · Codex"
            and owner == OWNER
            and state == job.state == State.FALLBACK
            and job.error
            and job.error.code == "unverified"
            and fixed(job)
            and job.summary is None
            and raw.get("usage", {}).get("attempted") is False
            and not usage.attempted
            and not usage.retries
            and usage.request_id is None
            and usage.first_ms is None
            and usage.input_tokens is None
            and usage.output_tokens is None
            and usage.structure == "unchecked"
        )
    except (OSError, sqlite3.Error, TypeError, ValueError, KeyError):
        return False


def confirm_new_batch(batch):
    """A named update requires its own marker and one successful original run. Never retry."""
    data, root, paths, marker = locations(batch)
    journal = batch.evidence / "冒烟记录.md"
    first = FOLLOWUPS.get(batch)
    if (
        marker.exists()
        or root.exists()
        or journal.is_symlink()
        or (first is None and journal.exists())
    ):
        raise SystemExit(
            "已有验证库或批次。保留原记录，请用 --read-back 回查，禁止重发。"
        )
    if batch == ACCOUNT_RESULT and not stopped_before_dispatch():
        raise SystemExit("未能确认原批次在账号核验时中止且未发生调用，禁止发送。")
    if first is not None:
        _, _, _, previous = locations(first)
        if not previous.is_file() or not journal.is_file():
            title = "首次发现" if first == DISCOVERY else "双击启动"
            raise SystemExit(f"未核实{title}的成功记录，不能开始本次更新验证。")
        rows = [
            r
            for r in journal.read_text(encoding="utf-8").splitlines()
            if re.match(r"^\| \d{4}-", r)
        ]
        if (
            len(rows) != 1
            or f"| {first.description} · ChatGPT 订阅 / " not in rows[0]
            or not rows[0].endswith("| 首测合规 | 0 | 通过 |")
        ):
            raise SystemExit("记录不符或已做过本次更新验证，禁止重发。")
    return data, root, paths, marker
