"""Local-only reading. Reconstruct content from verified records at each opening."""

import base64
import json
from hashlib import sha256

from pydantic import ValidationError
from sqlalchemy import select

from app.core.errors import AppError, conflict
from app.models.library import Entry, Origin, Project, ProjectLink, uid
from app.models.reading import FavoriteRun, ReadingFigure, ReadingPin
from app.repositories.owned import owned
from app.schemas import reading as spec
from app.schemas.project_topics import ReferenceQuery
from app.services import library, provenance
from app.services.reading_spans import select_span
from app.tools.documents import private_text
from app.tools.reading_png import inspect_png


def _digest(*parts):
    return sha256(json.dumps(parts, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def source(db, owner, reference):
    """Retained content, project membership and edition must still agree."""
    ref = reference
    row = owned(db, Entry, owner, ref.id, ref.version)
    proof = provenance.evidence(db, owner, ref.id, version=ref.version)
    kind = proof.body.kind
    if kind not in ("manual", "original") or proof.body.edition_id != ref.edition_id:
        raise conflict()
    # The absence of an imported answer survives a personal correction.
    # Only the verified manual edition can support a note in that case.
    if row.missing and not (
        row.category == "question"
        and not row.body
        and kind == "manual"
        and row.edits.get("body", "").strip()
    ):
        raise conflict()
    link = None
    if isinstance(ref, ReferenceQuery):
        project = owned(db, Project, owner, ref.project_id, ref.project_version)
        link = db.scalar(
            select(ProjectLink.id).where(
                ProjectLink.project_id == project.id,
                ProjectLink.owner_id == owner,
                ProjectLink.entry_id == row.id,
            )
        )
        if not link or project.state != "active":
            raise conflict()
    matches = []
    if kind == "original":
        if not any(item.relation == "supports" for item in proof.sources):
            raise conflict()
        matches = sorted(
            db.scalars(
                select(Origin.id).where(
                    Origin.owner_id == owner, Origin.entry_id == row.id, Origin.digest == row.digest
                )
            )
        )
        if not matches:
            raise conflict()
    body = library.effective(row)["body"]
    if private_text(body):
        raise conflict()
    return body, kind, _digest(kind, sha256(body.encode()).hexdigest(), link, matches)


def pin_digest(pin, source):
    return _digest("reading.v1", pin.owner_id, pin.id, pin.entry_id, pin.version, pin.binding, source)


def _figure_digest(figure, pin):
    return _digest(
        "reading.figure.v1",
        figure.owner_id,
        figure.id,
        figure.pin_id,
        figure.version,
        figure.binding,
        pin.fingerprint,
    )


def card(row):
    return spec.ReadingCard(id=row.id, version=row.version, created_at=row.created_at)


def listing(db, owner, offset, limit, pin_id=None):
    model = ReadingFigure if pin_id else ReadingPin
    stmt = select(model.id, model.version, model.created_at).where(model.owner_id == owner)
    if pin_id:
        stmt = stmt.where(model.pin_id == pin_id)
    rows = db.execute(
        stmt.order_by(model.created_at.desc(), model.id.desc()).limit(limit).offset(offset)
    )
    return [card(row) for row in rows]


def create(db, owner, data):
    ref = data.reference
    body, _, stamp = source(db, owner, ref)
    span = select_span(body, ref.start, ref.end, data.selection_utf16)
    checked_topic = isinstance(ref, ReferenceQuery) and data.selection_utf16 is None
    if not checked_topic and data.expected_quote is None:
        raise AppError("quote_required", "请同时核对选中的原话。", 422)
    if data.expected_quote is not None and data.expected_quote != span["quote"]:
        raise conflict()
    binding = spec.PinBinding(reference=ref, selection=(span["start"], span["end"]))
    pin = ReadingPin(
        id=uid(), owner_id=owner, version=1, entry_id=ref.id, binding=binding.model_dump_json()
    )
    pin.fingerprint = pin_digest(pin, stamp)
    db.add(pin)
    db.flush()
    return card(pin)


def current(db, owner, key, version):
    pin = owned(db, ReadingPin, owner, key, version)
    try:
        bound = spec.PinBinding.model_validate_json(pin.binding)
    except ValidationError:
        raise conflict() from None
    ref = bound.reference
    start, end = bound.selection
    if pin.entry_id != ref.id or not ref.start <= start < end <= ref.end:
        raise conflict()
    # This exception is read-only for a saved selection. A stale reference alone
    # can never create a pin or establish permission for a revised article.
    version = owned(db, Entry, owner, ref.id).version
    if ref.version != version:
        run = db.get(FavoriteRun, (ref.id, owner))
        if not run or not (run.start_version <= ref.version < version == run.end_version):
            raise conflict()
    body, kind, stamp = source(db, owner, ref.model_copy(update={"version": version}))
    if pin.fingerprint != pin_digest(pin, stamp):
        raise conflict()
    return pin, bound, body, kind, version


def view(db, current_pin, context, offset=0):
    pin, bound, body, kind, version = current_pin
    return spec.PinView(
        **card(pin).model_dump(),
        reference=bound.reference,
        current_version=version,
        kind=kind,
        span=select_span(body, *bound.selection, context=context),
        figures=listing(db, pin.owner_id, offset, 25, pin.id),
    )


def _region(rect, width, height):
    x, y, right, bottom = rect
    if not (0 <= x < right <= width and 0 <= y < bottom <= height):
        raise AppError("invalid_rect", "请在原图范围内选择非空区域。", 422)


def _caption(body, bounds):
    return select_span(body, *bounds)["quote"] if bounds else None


def attach(db, owner, key, data, decoded):
    pin, _, body, _, _ = current(db, owner, key, data.version)
    raw, width, height = decoded
    _region(data.rect, width, height)
    if (data.caption_range is None) != (data.expected_caption is None):
        raise AppError("caption_required", "请同时核对图注原话和位置。", 422)
    if _caption(body, data.caption_range) != data.expected_caption:
        raise conflict()
    binding = spec.FigureBinding(
        width=width,
        height=height,
        sha256=sha256(raw).hexdigest(),
        rect=data.rect,
        caption_range=data.caption_range,
    )
    figure = ReadingFigure(
        id=uid(),
        owner_id=owner,
        version=1,
        pin_id=pin.id,
        binding=binding.model_dump_json(),
        original=raw,
    )
    figure.fingerprint = _figure_digest(figure, pin)
    db.add(figure)
    db.flush()
    return card(figure)


def occurrence(db, owner, key, figure_id, version):
    figure = owned(db, ReadingFigure, owner, figure_id, version)
    if figure.pin_id != key:
        raise AppError("not_found", "找不到这处附图。", 404)
    return figure


def original(db, owner, key, pin_version, figure_id, version, context):
    active = current(db, owner, key, pin_version)
    pin, _, body, _, _ = active
    figure = occurrence(db, owner, key, figure_id, version)
    if figure.fingerprint != _figure_digest(figure, pin):
        raise conflict()
    try:
        info = spec.FigureBinding.model_validate_json(figure.binding)
        raw = figure.original
        if (
            type(raw) is not bytes
            or sha256(raw).hexdigest() != info.sha256
            or inspect_png(raw) != (info.width, info.height)
        ):
            raise conflict()
        _region(info.rect, info.width, info.height)
        caption = _caption(body, info.caption_range)
    except (AppError, ValidationError):
        raise conflict() from None
    return spec.FigureView(
        **card(figure).model_dump(),
        **info.model_dump(),
        caption=caption,
        pin=view(db, active, context),
        content=base64.b64encode(raw).decode("ascii"),
    )
