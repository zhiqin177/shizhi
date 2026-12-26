"""One draft, one request. Reconstruct every quotation from its verified pin."""

import json
from dataclasses import asdict, dataclass

from sqlalchemy import select

from app.core.errors import AppError, conflict
from app.models.companion import Dialogue, ReadingEvidence
from app.repositories.owned import owned
from app.schemas import companion as spec
from app.services import companion, companion_passages, reading
from app.services import companion_routing as routing
from app.services.reading_spans import select_span

_MESSAGES = {
    "direct": "原文里有这句话。",
    "related": "可以先看看原文里的这些线索。",
    "clarify": "这几处说的是不同对象。你想了解哪一个？",
    "conflict": "原文里有不同说法，先把它们放在一起核对。",
    "none": "这一段没找到相关原句。可以换一段看看。",
    "unavailable": "这次没能核对原文。原来的划线和问题还在。",
}
_PATHS = {
    "first": {"direct", "none", "unavailable"},
    "stop": {"unavailable"},
    "second": {"related", "clarify", "conflict", "none"},
    "preserve": {"clarify", "conflict"},
    "restrain": {"related"},
}


@dataclass(frozen=True)
class Material:
    sample: dict
    binding: str
    anchor: str
    body: str
    positions: tuple[tuple[int, int], ...]


def material(db, owner, key, version):
    row = owned(db, Dialogue, owner, key, version)
    if row.scope != "paragraph" or not row.draft.strip():
        raise AppError("paragraph_required", "请先选「本段」并填写问题。", 422)
    active = reading.current(db, owner, row.pin_id, row.pin_version)
    _, bound, body, _, _ = active
    start, end = bound.selection
    left, right = companion_passages._bounds(body, start, end)
    invalid = AppError("short_paragraph_required", "请在不超过五句的短段内选中一句话。", 422)
    # Never trim, concatenate across paragraphs, or search again by quotation text.
    if right - left > 1250 or "\n" in body[start:end] or "\r" in body[left:right]:
        raise invalid
    positions = tuple(m.span() for m in companion_passages._CLAUSE.finditer(body, left, right))
    lines = [body[a:b] for a, b in positions]
    index = next((i for i, (a, b) in enumerate(positions, 1) if a <= start < end <= b), None)
    if (
        index is None
        or len(lines) > 5
        or "".join(lines) != body[left:right]
        or any(len(s) > 320 or not s.strip() for s in lines)
    ):
        raise invalid
    companion._safe(row.draft)
    companion._safe(body[left:right])
    sample = dict(question=row.draft, selection=index, sentences=lines)
    if len(routing.dump(routing.envelope(sample)).encode()) > 1250:
        raise invalid
    return Material(
        sample, routing.binding(sample), companion._fingerprint(row, active), body, positions
    )


def _stamp(row):
    return companion._hash(
        "companion.evidence.v1",
        row.owner_id,
        row.dialogue_id,
        row.draft_version,
        row.request_id,
        row.binding,
        row.anchor,
        row.result,
    )


def lookup(db, owner, key, version, request_id, current):
    row = db.scalar(
        select(ReadingEvidence).where(
            ReadingEvidence.owner_id == owner, ReadingEvidence.request_id == request_id
        )
    )
    if row is not None and (
        row.dialogue_id != key
        or row.draft_version != version
        or row.anchor != current.anchor
        or row.binding != current.binding
        or row.fingerprint != _stamp(row)
    ):
        raise conflict()
    return row


def reserve(db, owner, key, data, current):
    prior = db.scalar(
        select(ReadingEvidence.id).where(
            ReadingEvidence.dialogue_id == key, ReadingEvidence.draft_version == data.version
        )
    )
    if prior is not None:
        raise conflict()
    row = ReadingEvidence(
        owner_id=owner,
        dialogue_id=key,
        draft_version=data.version,
        request_id=data.request_id,
        binding=data.binding,
        anchor=current.anchor,
    )
    row.fingerprint = _stamp(row)
    db.add(row)
    db.flush()
    return row.id


def render(row, current, result=None):
    if row is None:
        raise AppError("not_found", "找不到这次核对。", 404)
    if result is not None:
        if row.result is not None:
            raise conflict()
        row.result = routing.dump(asdict(result))
        row.fingerprint = _stamp(row)
    if row.result is None:
        raise AppError("evidence_pending", "这次核对尚无结果，已阻止重复发送。", 409)
    try:
        raw = json.loads(row.result)
        if type(raw["refs"]) is not list:
            raise ValueError()
        raw["refs"] = tuple(raw["refs"])
        item = routing.Selection(**raw)
        routing.validate(item.mode, item.refs, len(current.positions))
        if item.mode not in _PATHS[item.path] or item.used_g is not (item.path != "first"):
            raise ValueError()
    except (KeyError, TypeError, ValueError, RecursionError):
        raise conflict() from None
    return spec.EvidenceView(
        version=row.draft_version,
        request_id=row.request_id,
        message=_MESSAGES[item.mode],
        citations=[select_span(current.body, *current.positions[i - 1]) for i in item.refs],
        **asdict(item),
    )
