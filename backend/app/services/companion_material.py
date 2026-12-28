"""Resolve one local answer again. Browser positions are assertions, never source text."""

import re
import unicodedata

from sqlalchemy import select

from app.core.errors import AppError, conflict
from app.models.companion import Dialogue
from app.models.library import Entry, Origin, Source
from app.repositories.owned import owned, snapshot
from app.schemas import companion_model as spec
from app.schemas.library_ask import Ask
from app.schemas.project_topics import Position
from app.services import companion, library, library_ask, model_choices, reading, reading_space
from app.services.organizer import PRIVATE
from app.services.permissions import sanitize
from app.services.research import INJECTION
from app.tools.documents import private_text

# Never rewrite around a safety rejection. Original whitespace is part of the
# approved quote and must compare exactly at dispatch and when returning a reply.
_BLOCK = re.compile(
    r"\x60\x60\x60|[{}<>]|(?:^|\s)[~.]/|(?:^|[\s：:(（])/[\w.-]+|\\|www\."
    r"|(?:密码|密钥|口令|令牌|邀请码|账号|用户编号|身份证|内部资料|不可外发|私密|通讯录)"
    r"|(?:password|api[ _-]?key|access[ _-]?token|cookie|bearer)\b"
    r"|(?:[a-z0-9-]+\.)+(?:com|net|org|cn|io|ai|dev|local|internal|example|test|invalid)\b",
    re.I,
)


def safe(value):
    plain = unicodedata.normalize("NFKC", value)
    for text in (value, plain):
        probe = " ".join(text.split())
        if (
            not probe
            or private_text(text)
            or private_text(probe)
            or any(unicodedata.category(c) in ("Cf", "Cs", "Co") for c in text)
            or PRIVATE.search(probe)
            or _BLOCK.search(probe)
            or INJECTION.search(probe)
            or sanitize(probe, set()) != probe
        ):
            raise AppError("unsafe_content", "仅可选公开且无敏感信息的短句。", 422)


def boundary(db, owner):
    # Do not rerun an unbounded corpus search or a vector model under a writer
    # lock. In addition to the individual edition checks, invalidate when a new
    # entry or a refreshed retrieval preference may have changed the answer.
    latest = db.execute(
        select(Entry.id, Entry.updated_at, Entry.version)
        .where(Entry.owner_id == owner)
        .order_by(Entry.updated_at.desc(), Entry.id.desc())
        .limit(1)
    ).first()
    return tuple(latest or ()), model_choices.choice_stamp(db, owner, "retrieval", "rerank")


def prepare(factory, owner, source):
    """Only an exact current, complete local search can supply a library interpretation."""
    if isinstance(source, spec.CompanionTurn):
        return None
    safe(source.question)
    with snapshot(factory) as db:
        stamp = boundary(db, owner)
    result = library_ask.ask(factory, owner, Ask(q=source.question))
    if result.status != "evidence" or result.truncated:
        raise AppError("no_evidence", "现有原文不足或有冲突，请先在本机查证。", 409)
    checked = [Position(**item.model_dump(include=set(Position.model_fields))) for item in result.items]
    if checked != source.items:
        raise conflict()
    return stamp


def _turn(db, owner, source):
    space = reading_space.state(db, owner)
    if space.session_version != source.session_version or space.dialogue_id != source.dialogue_id:
        raise conflict()
    row = owned(db, Dialogue, owner, source.dialogue_id, source.dialogue_version)
    if source.number > row.turn_count:
        raise conflict()
    view = companion.detail(db, owner, row.id, row.version, row.turn_count - source.number, 1, 0)
    (turn,) = view.turns
    if (
        turn.id != source.turn_id
        or turn.number != source.number
        or view.pin.current_version != source.entry_version
        or not turn.citation
        or turn.status not in ("selected", "excerpt")
        or turn.origin_kind != "original"
    ):
        raise conflict()
    position = Position(
        id=view.pin.reference.id,
        version=source.entry_version,
        edition_id=view.pin.reference.edition_id,
        start=turn.citation.start,
        end=turn.citation.end,
    )
    return turn.question, [position]


def _verified_quote(db, owner, item):
    body, kind, stamp = reading.source(db, owner, item)
    row = owned(db, Entry, owner, item.id, item.version)
    if (
        kind != "original"
        or item.end > len(body)
        or row.missing
        or "body" in row.edits
        or library.edition_body(db, owner, item.id, item.edition_id).body != body
    ):
        raise conflict()
    # Retained local history can survive revocation. It no longer authorizes
    # sending an excerpt. An individually imported report has no source grant.
    matches = db.execute(
        select(Origin.id, Origin.kind, Origin.source_id, Source.version, Source.enabled)
        .outerjoin(Source, (Source.id == Origin.source_id) & (Source.owner_id == owner))
        .where(Origin.owner_id == owner, Origin.entry_id == row.id, Origin.digest == row.digest)
        .order_by(Origin.id)
    )
    grants = [
        (key, source, version)
        for key, origin, source, version, enabled in matches
        if enabled or (source is None and origin == "manual")
    ]
    if not grants:
        raise conflict()
    return body[item.start : item.end], (stamp, grants)


def resolve(db, owner, source, stamp):
    if isinstance(source, spec.CompanionTurn):
        question, items = _turn(db, owner, source)
    else:
        if boundary(db, owner) != stamp:
            raise conflict()
        question = source.question
        items = source.items
    safe(question)
    materials = [spec.CompanionInput(ref="Q", text=question)]
    origins = []
    for index, item in enumerate(items):
        quote, anchor = _verified_quote(db, owner, item)
        origins.append(anchor)
        if isinstance(source, spec.CompanionTurn) or index in source.selected:
            safe(quote)
            materials.append(spec.CompanionInput(ref=f"E{index + 1}", text=quote))
    return materials, origins
