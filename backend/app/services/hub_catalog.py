"""Discover candidates only. Do not manufacture permissions from model names."""

import json
import re
from collections import OrderedDict

from app.core.config import ALLOWED_MODEL, secret_in
from app.core.errors import AppError
from app.schemas import model_hub as spec
from app.services import voice_hub
from app.tools import providers
from app.tools.documents import private_text

# An OpenAI-compatible /models response often contains only IDs. They are hints
# for the picker, not an entitlement or proof of a working endpoint.
_TEXT = re.compile(
    r"(^|/)(gpt[-.]|o[134](?:-|$)|deepseek|qwen|claude|gemini|llama|mistral|kimi|doubao|glm|grok|mimo|xiaomi|yi-|minimax|moonshot|chatgpt|ernie|hunyuan|nova-|command-)"
)
_IMAGE = re.compile(
    r"(?:^|[-/_.])(vl|vision|omni|llava|multimodal)(?:[-/_.]|$)|gpt-4o|gpt-4\.1|gpt-5|gemini-(?:[23])|claude-(?:3|sonnet|opus|haiku)"
)
_OTHER = re.compile(
    r"imagen|imagegen|image-generation|gpt-image|dall-e|stable-diffusion|video|seedance|seedream|sora-|moderation|music|image-edit|recraft|flux|asr|tts|transcribe|whisper|realtime|audio|speech|live-"
)
_RANK = re.compile("rerank|re-rank")
_VECTOR = re.compile("embedding|embed-|bge-|gte-")


def _strings(values):
    return {s.lower() for s in values if isinstance(s, str)} if isinstance(values, list) else set()


def candidates(service, name, record, *, base_url=None):
    domain = str(record.get("domain", "")).lower()
    kind = str(record.get("type", "")).lower()
    features = record.get("features")
    if not isinstance(features, dict):
        features = {}
    inputs = _strings(record.get("input_modalities")) or _strings(features.get("input_modalities"))
    outputs = _strings(record.get("output_modalities")) or _strings(features.get("output_modalities"))
    apis = _strings(record.get("supported_apis")) or _strings(features.get("supported_apis"))
    if str(record.get("status", "")).lower() in {
        "retired",
        "offline",
        "shutdown",
        "disabled",
        "unavailable",
    }:
        return []
    mid = name.lower()
    if domain in {"imagegeneration", "videogeneration", "3dgeneration"}:
        return []
    spoken = [
        task
        for task in ("voice_input", "voice_output")
        if voice_hub.supports(service, name, task, base_url=base_url)
    ]
    if domain == "audio" or _OTHER.search(mid):
        return spoken
    if _RANK.search(mid) or kind == "rerank":
        return ["rerank"]
    if domain == "embedding" or kind == "embedding" or _VECTOR.search(mid):
        if "image" in mid or "vision" in mid or (inputs and "text" not in inputs):
            return []
        return ["retrieval"]
    if outputs and "text" not in outputs:
        return spoken
    if apis and not any("chat" in v for v in apis):
        return spoken
    # OpenAI-compatible directories often omit all metadata. A neutral
    # deployment name is eligible for a trial; it is never a verified model.
    text = (
        (not domain and not kind and not inputs)
        or any("chat" in endpoint for endpoint in apis)
        or domain in {"llm", "vlm"}
        or kind in {"llm", "chat", "language"}
        or _TEXT.search(mid)
        or "text" in inputs
    )
    tasks = ["chat", "text"] if text and (not inputs or "text" in inputs) else []
    if "image" in inputs or (not inputs and (domain == "vlm" or _IMAGE.search(mid))):
        tasks.append("vision")
    return [*tasks, *spoken]


def entries(raw, service, secrets, *, base_url=None):
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        raise providers.ProviderError("no_directory") from None
    items = data.get("data") if isinstance(data, dict) and "error" not in data else None
    if not isinstance(items, list) or len(items) > 4096 or data.get("has_more"):
        raise providers.ProviderError("no_directory")
    result = OrderedDict()
    for record in items:
        name = record.get("id") if isinstance(record, dict) else None
        if (
            not isinstance(name, str)
            or not ALLOWED_MODEL.fullmatch(name)
            or private_text(name)
            or secret_in(name, *secrets)
        ):
            continue
        tasks = candidates(service, name, record, base_url=base_url)
        if name in result:
            # Contradictory modality reports must not create additional capabilities.
            tasks = [t for t in tasks if t in result[name].tasks]
        result[name] = spec.HubEntry(id=name, tasks=tasks)
    if not result:
        raise providers.ProviderError("no_directory")
    return list(result.values())


def combine(service, old, incoming, manual, secrets, keep):
    prior = {m.id: m for m in old} if keep else {}
    selected = {m.id: m.model_copy(deep=True) for m in incoming if not m.manual}
    for item in selected.values():
        item.tasks = [t for t in item.tasks if t not in item.extra]
        item.extra = []
    if manual is None:
        manual = [
            spec.HubManual(id=m.id, task=t)
            for m in prior.values()
            for t in (m.tasks if m.manual else m.extra)
        ]
    for row in manual:
        if private_text(row.id) or secret_in(row.id, *secrets):
            raise AppError("secret_in_metadata", "模型名不能包含凭据。", 422)
        if row.id in selected and not selected[row.id].manual:
            if row.task in selected[row.id].tasks:
                continue
            selected[row.id].extra.append(row.task)
        item = selected.setdefault(row.id, spec.HubEntry(id=row.id, tasks=[], manual=True))
        if row.task not in item.tasks:
            item.tasks.append(row.task)
    for item in selected.values():
        previous = prior.get(item.id)
        item.verified = [t for t in item.tasks if previous and t in previous.verified]
        item.denied = [t for t in item.tasks if previous and t in previous.denied]
    if not selected:
        raise AppError("probe_directory", "请先读取目录或补录模型。", 422)
    return list(selected.values())
