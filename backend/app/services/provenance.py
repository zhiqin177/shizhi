"""Read-only evidence for a displayed text. A collection trace is not a citation."""

import re

from sqlalchemy import LargeBinary, and_, case, cast, func, literal_column, or_, select

from app.core.errors import AppError
from app.models.library import Edition, Entry, Origin, Source
from app.repositories.owned import owned
from app.schemas.library import EntryEvidence, FieldEvidence, SourceEvidence
from app.services.report_identity import ReportIdentity, report_digest
from app.tools import daily


def _content_key(question, original, body):
    if not body:
        return None
    if question:
        # The question key also covers the turn's answer and, for long prompts,
        # material not recoverable from the folded title. Never reconstruct it.
        return original.digest if original is not None and original.body == body else None
    return report_digest(body)


def supports_body(entry: Entry, origin: Origin) -> bool:
    """Does this retained origin independently support the current visible body?"""
    if origin.owner_id != entry.owner_id or origin.entry_id != entry.id:
        return False
    body = entry.edits.get("body", entry.body)
    key = _content_key(entry.category == "question", entry, body)
    return key is not None and origin.digest == key


def _report_key(text):
    # Let SQLite pass bytes. Repeated reads needn't decode a whole report
    # to discover that its exact source text has already been checked.
    return func.library_report_digest(cast(text, LargeBinary))


def matching_origin(owner, source, body, content, labels):
    """Find one retained file satisfying every condition which needs a source."""
    scope = [Origin.owner_id == owner]
    if source:
        scope.append(Origin.kind == source)
    candidates = select(Origin.entry_id).where(*scope)
    origins = select(Origin.digest).where(*scope, Origin.entry_id == Entry.id).correlate(Entry)
    question = Entry.category == "question"
    edited = func.json_type(Entry.edits, "$.body").is_not(None)

    def proof(matches):
        # Compare the big text per entry, not per alias. For unedited reports, discard
        # all stale digests before recomputing the exact (never folded) hash.
        exact = _report_key(body)
        personal = exact.in_(matches)
        if matches is not origins and len(content) > 1:
            # Don't evaluate the edited text terms once per old filename if
            # no retained digest can support that edit at all.
            personal = case((exact.in_(origins), personal), else_=False)
        return case(
            (
                question,
                and_(
                    body == Entry.body,
                    matches.where(or_(Entry.body == "", Origin.digest == Entry.digest)).exists(),
                ),
            ),
            (edited, personal),
            else_=case(
                (
                    matches.where(Origin.digest == Entry.digest).exists(),
                    Entry.digest == _report_key(Entry.body),
                ),
                else_=False,
            ),
        )

    if not content:
        return and_(Entry.id.in_(candidates), proof(origins))
    text = and_(*content.values())
    locators = {word: Origin.locator.icontains(word, autoescape=True) for word in content}
    any_locator = or_(*locators.values())
    positioned = origins.where(any_locator)
    shared = []
    if len(content) > 1:
        for word, in_text in content.items():
            locator = locators[word]
            positioned = positioned.where(or_(locator, in_text))
            if not source:
                shared.append(or_(locator, labels[word], Entry.body.icontains(word, autoescape=True)))

    if source:
        return and_(
            Entry.id.in_(candidates),
            case((text, proof(origins)), else_=proof(positioned)),
        )

    # Local navigation via the current base is not a claim that it supports
    # the correction. Body-only terms must occur in both texts.
    navigable = positioned.where(Origin.digest == Entry.digest, *shared).exists()
    base = case(
        (
            and_(~question, edited, navigable),
            Entry.digest == _report_key(Entry.body),
        ),
        else_=False,
    )
    return or_(text, and_(Entry.id.in_(candidates.where(any_locator)), or_(proof(positioned), base)))


def _latest(db, scope, *, manual, before=None):
    # Insertion order in this entry, not a source timestamp or a random UUID.
    # Keep old bodies out of the response and read only the required snapshots.
    position = literal_column("rowid")
    query = select(Edition).where(
        *scope, Edition.reason == "manual" if manual else Edition.reason != "manual"
    )
    if before is not None:
        query = query.where(position < before)
    return db.scalar(query.order_by(position.desc()).limit(1))


def _field(name, value, original, manual, edited, latest_manual):
    if original is not None and getattr(original, name) == value:
        # A personal edit cannot submit an empty answer. A later non-empty
        # override must never change which edition proves this earlier gap.
        if name == "body" and not value:
            return FieldEvidence(kind="missing", edition_id=original.id)
        if not edited:
            return FieldEvidence(kind="original", edition_id=original.id)
    if manual is None or getattr(manual, name) != value:
        return FieldEvidence(kind="unknown", edition_id=None)
    # A manual snapshot also contains the untouched fields. An older, equal
    # value alone cannot tell when the owner first set an override.
    known = edited and (latest_manual or (original is not None and getattr(original, name) != value))
    return FieldEvidence(kind="manual" if known else "unknown", edition_id=manual.id)


def daily_locator(kind, day, code):
    label = daily.CHANNEL_NAMES.get(kind, daily.DEFAULT_TITLE).removesuffix(" 日报")
    return f"{label} · {day} · {code}"


def traces(db, owner, *scope):
    # Never use the shared format tag or a historical locator as proof of
    # a publisher. Keep the original date and short code without a migration.
    rows = (
        select(Origin, Source.kind)
        .outerjoin(Source, (Source.id == Origin.source_id) & (Source.owner_id == owner))
        .where(Origin.owner_id == owner, *scope)
    )
    for origin, kind in db.execute(rows):
        locator = origin.locator
        if origin.kind == "grok_daily":
            match = re.fullmatch(r".+ · ([0-9]{4}-[0-9]{2}-[0-9]{2}) · ([0-9a-f]{7})", locator)
            locator = (
                daily_locator(kind, *match.groups())
                if match
                else daily.CHANNEL_NAMES.get(kind, daily.DEFAULT_TITLE)
            )
        yield origin, locator


def _sources(db, owner, key, source_id):
    scope = [Origin.entry_id == key]
    if source_id is not None:
        # Only a grant attached to this entry may identify a particular file.
        # Do not return paths, internal fingerprints or grant IDs in the trace.
        scope.append(
            Origin.source_id.in_(
                select(Source.id).where(Source.owner_id == owner, Source.id == source_id)
            )
        )
    return traces(db, owner, *scope)


def _disambiguate(sources):
    # Different grants can expose identical public traces. A caller cannot
    # assign conflicting claims by list position or filename.
    by_trace = {}
    for item in sources:
        trace = (item.source, item.locator, item.observed_at, item.size)
        by_trace.setdefault(trace, []).append(item)
    for group in by_trace.values():
        if len(group) > 1 and len({item.relation for item in group}) > 1:
            for item in group:
                item.relation = "unknown"


def evidence(db, owner, key, *, edition_id=None, version=None, source_id=None):
    entry = owned(db, Entry, owner, key, version)
    scope = (Edition.owner_id == owner, Edition.entry_id == key)
    manual = None
    latest_manual = False
    edited = entry.edits
    if edition_id is None:
        title = edited.get("title", entry.title)
        body = edited.get("body", entry.body)
        original = _latest(db, scope, manual=False)
        if original is not None and original.digest != entry.digest:
            original = None
        if "title" in edited or "body" in edited:
            manual = _latest(db, scope, manual=True)
            latest_manual = True
    else:
        selected = db.execute(
            select(Edition, literal_column("rowid")).where(*scope, Edition.id == edition_id)
        ).one_or_none()
        if selected is None:
            raise AppError("not_found", "找不到这份原文。", 404)
        snapshot, position = selected
        title, body = snapshot.title, snapshot.body
        if snapshot.reason == "manual":
            manual = snapshot
            original = _latest(db, scope, manual=False, before=position)
            if original is not None and original.digest != manual.digest:
                original = None
            latest_manual = _latest(db, scope, manual=True) is snapshot
        else:
            original = snapshot
            edited = {}

    title_ref = _field("title", title, original, manual, "title" in edited, latest_manual)
    body_ref = _field("body", body, original, manual, "body" in edited, latest_manual)
    question = entry.category == "question"
    content_key = _content_key(question, original, body)
    sources = []
    legacy = None
    for origin, locator in _sources(db, owner, key, source_id):
        if content_key is None:
            relation = "unknown"
        elif origin.digest == content_key:
            relation = "supports"
        elif question:
            # A newly anchored prompt can have the same displayed question
            # and answer, without proving the old prompt's unrecorded middle.
            relation = "unknown" if origin.digest != entry.digest else "historical"
        else:
            # A case-folded v1 match may conflate units, superscripts or tables.
            if legacy is None:
                legacy = ReportIdentity(body).legacy
            relation = "unknown" if origin.digest == legacy else "historical"
        sources.append(
            SourceEvidence(
                source=origin.kind,
                locator=locator,
                observed_at=origin.observed_at or origin.created_at,
                size=origin.size,
                relation=relation,
            )
        )
    if source_id is not None and not sources:
        raise AppError("not_found", "找不到这份原文。", 404)
    _disambiguate(sources)
    return EntryEvidence(
        id=entry.id,
        version=entry.version,
        edition_id=edition_id,
        title=title_ref,
        body=body_ref,
        sources=sources,
    )
