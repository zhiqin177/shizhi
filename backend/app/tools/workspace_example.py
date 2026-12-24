"""A synthetic project with two updates. No real workspace paths or identifiers."""

from app.schemas.workspace import Capture, Scope
from app.services.research import digest
from app.tools.workspace import parse_facts, summarize_sessions

EXAMPLE = Scope(mode="example", name="棠页阅读", workspace=digest("garden"), product=digest("leaf"))
HISTORY = "2026-11-12 09:00  阶段2-1 验收通过 → 阶段2-2\n"
FLOW = "阶段=阶段2-2\n状态=等验收\n"
SUMMARY = """# 棠页阅读 · 项目状态
## 当前阶段
- 阶段：2 后端（第 2 阶段，原句定位）
- 项目方向：长文阅读与摘记回查
- 最近更新：2026-11-13
- 上次停在：选段摘记已经验收。原句定位通过自检，等待读者验收。
- 下一步：验证报告插入目录后，旧摘记还能否回到原句。
## 阶段历史
- 阶段：1 旧方案
- 截止日期：2026-01-01
"""


def sample_capture(scenario):
    summary = SUMMARY
    if scenario in {"change", "conflict"}:
        summary = summary.replace("2026-11-13", "2026-11-14")
        summary = summary.replace(
            "验证报告插入目录后，旧摘记还能否回到原句。",
            "检查两处出现相同句子时，能否让读者选对位置。\n- 截止日期：2026-11-18",
        )
    if scenario == "conflict":
        summary = summary.replace("第 2 阶段，原句定位", "第 3 阶段，跨设备分享")
    return Capture(
        scope=EXAMPLE,
        facts=parse_facts(EXAMPLE.name, summary, FLOW, HISTORY),
        activity=summarize_sessions(
            [
                ("codex", "a", False),
                ("codex", "a", True),
                ("codex", "b", True),
                ("deepseek-harness", "c", True),
            ],
            workspace_match=True,
        ),
    )
