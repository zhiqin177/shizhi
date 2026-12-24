import json
import re
from pathlib import Path

from app.core.errors import AppError
from app.schemas.contracts import Category, Example, Material, NewJob, Point, Provider, SettingsView

SAMPLES = json.loads(
    (Path(__file__).parents[1] / "resources/examples.json").read_text(encoding="utf-8")
)
URL = re.compile(r"(?:https?://|www\.)[^\s，。；]+", re.I)
UNSAFE = re.compile(
    r"@|(?:https?|ftp|file)://|\b(?:\d{1,3}\.){3}\d{1,3}\b|(?:\+?\d[\s-]*){8,}"
    r"|sk-[\w-]{6,}|AKID\w{6,}|(?:password|密钥|邀请码|token|api[_ -]?key)\s*[:=：]"
    r"|/(?:Users|home|var|private|etc)/|[\x00-\x08\x0b-\x1f]",
    re.I,
)
HIDDEN = {term for row in SAMPLES for term in row.get("redact", [])}
METERED = frozenset((Provider.DEEPSEEK, Provider.API))


def example_list() -> list[Example]:
    return [Example(**{k: row[k] for k in ("id", "category", "title", "note")}) for row in SAMPLES]


def sanitize(text: str, names: set[str]) -> str | None:
    # This stage only accepts reviewed synthetic fixtures. Do not infer that arbitrary
    # user documents are safe for export just because this pass found no matches.
    text = URL.sub("", text).removesuffix("详情 ").strip()
    for phrase in sorted(names, key=len, reverse=True):
        text = text.replace(phrase, "〔已隐去〕")
    if not text or len(text) > 400 or UNSAFE.search(text) or any(x in text for x in HIDDEN):
        return None
    return text


def project_materials(job: NewJob) -> tuple[list[Material], list[str]]:
    if job.purpose == "connection":
        return [Material(ref="T1", category=Category.PUBLIC, text="测试材料，今日样例检查正常。")], []
    selected = set(job.categories)
    safe, skipped = [], []
    for row in SAMPLES:
        if row["category"] not in selected:
            continue
        if "reason" in row:
            skipped.append(f"{row['id']} · {row['reason']}")
            continue
        if row["category"] == "project":
            due = "期限未定" if row["due"] == "未定" else f"需在 {row['due']}完成"
            value = f"项目 {row['id']} 处于{row['stage']}阶段，{due}。下一步要{row['next']}"
        else:
            value = row["excerpt"]
        for phrase in row.get("omit", []):
            value = value.replace(phrase, "")
        masked = sanitize(value, set(row.get("redact", ())))
        if not masked:
            skipped.append(f"{row['id']} · 无法可靠脱敏。")
            continue
        safe.append(Material(ref=row["id"], category=row["category"], text=masked))
    return safe, skipped


def excerpt(materials: list[Material]) -> list[Point]:
    return [Point(text=m.text, refs=[m.ref]) for m in materials]


def check_budget(provider: Provider, settings: SettingsView, accepted: bool):
    if provider in METERED and (not settings.metered_allowed or not accepted):
        raise AppError("metered_disabled", "按量调用尚未授权，保留本机摘录。", 403)
    if provider == Provider.LOCAL:
        raise AppError("local_only", "本机摘录不需要发送。", 409)
    if provider == Provider.API and not settings.enabled:
        raise AppError("api_disabled", "请先在自填 API 中保存并启用接口。", 409)


def verified_examples(materials: list[Material]) -> list[Material]:
    """Only an exact, byte-for-byte content match can pass the local regression boundary."""
    reference = Path(__file__).parents[1] / "resources/library_check.json"
    approved = [
        Material.model_validate(row) for row in json.loads(reference.read_text(encoding="utf-8"))
    ]
    if (
        materials != approved
        or [x.ref for x in approved] != ["R1", "R2", "R3", "P1", "P2"]
        or any(sanitize(item.text, set()) != item.text for item in approved)
    ):
        raise AppError("unexpected_sample", "验收材料不是已核对的五条虚构样本，已停止。", 403)
    return approved


def verified_insights(materials: list[Material]) -> list[Material]:
    """Local fixtures only. Reading a daily source never authorizes a model request."""
    reference = Path(__file__).parents[1] / "resources/insights_check.json"
    approved = [
        Material.model_validate(row) for row in json.loads(reference.read_text(encoding="utf-8"))
    ]
    if (
        materials != approved
        or [m.ref for m in approved] != ["N1", "N2", "N3", "N4", "N5"]
        or any(m.category != Category.PUBLIC or sanitize(m.text, set()) != m.text for m in approved)
    ):
        raise AppError("unexpected_sample", "日报验证仅限已核对的五条虚构样本。", 403)
    return approved
