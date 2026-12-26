"""Rank the owner's current library before paging. No writes or model dispatch."""

from dataclasses import dataclass
from heapq import heappush, heappushpop

from sqlalchemy import and_, func, select

from app.core.errors import AppError, conflict
from app.models.library import Entry, Origin, ProjectLink
from app.models.topic_review import TopicReview
from app.schemas import topic_recall as spec
from app.schemas.project_topics import TopicQuery
from app.services import project_topics, provenance, recall_rank, topic_planner, topic_signal

# Limit expensive trace reads per page, never the corpus scanned for ranking.
TRACE_LIMIT = 96
WIDTH = 320


@dataclass(frozen=True, order=True, slots=True)
class Slot:
    rank: tuple[int, bool, int, str]
    version: int
    link: str | None
    start: int


def _context(db, owner, query, now):
    data, _ = project_topics._snapshot(
        db, owner, TopicQuery(project_id=query.project_id, project_version=query.project_version), now
    )
    plan = topic_planner.plan_topics(data)["projects"][0]
    if not any(t["key"] == "retrieval" for t in plan["topics"]):
        raise AppError("topic_unavailable", "当前项目没有待核对的检索选题。", 409)
    return data


def _scope(owner, q):
    link = and_(
        ProjectLink.owner_id == owner,
        ProjectLink.project_id == q.project_id,
        ProjectLink.entry_id == Entry.id,
    )
    seen = (
        select(TopicReview.id)
        .where(
            TopicReview.owner_id == owner,
            TopicReview.project_id == q.project_id,
            TopicReview.project_version == q.project_version,
            TopicReview.entry_id == Entry.id,
            TopicReview.entry_version == Entry.version,
            TopicReview.link_id == ProjectLink.id,
        )
        .correlate(Entry, ProjectLink)
        .exists()
    )
    # This first pass rules out obviously unsupported originals. Full proof is
    # verified for each returned span, including for unlinked suggestions.
    retained = (
        select(Origin.id)
        .where(Origin.owner_id == owner, Origin.entry_id == Entry.id, Origin.digest == Entry.digest)
        .exists()
    )
    return (
        select(Entry.id, Entry.version, Entry.updated_at, ProjectLink.id, Entry.body)
        .outerjoin(ProjectLink, link)
        .where(
            Entry.owner_id == owner,
            Entry.missing == "",
            Entry.body != "",
            func.json_type(Entry.edits, "$.body").is_(None),
            retained,
            ~seen,
        )
    )


def _span(body, versions):
    # Preserve original codepoint coordinates. Overlap adjacent excerpts, so
    # evidence near a boundary is not lost. The last window reaches the tail.
    best = (0, False, 0)
    for start in range(0, len(body), WIDTH // 2):
        quote = body[start : start + WIDTH]
        if topic_planner.matches_version(versions, body, start, start + WIDTH):
            weight = recall_rank.score(quote)
            complete = start + WIDTH >= len(body) or quote.endswith(
                ("。", "！", "？", ".", "!", "?", "\n")
            )
            if (weight, complete) > best[:2]:
                best = weight, complete, start
        if start + WIDTH >= len(body):
            break
    return best[0], best[2]


def _rank(db, owner, q, versions):
    heap = []
    after = q.cursor
    boundary = (after.score, after.linked, after.updated_at, after.id) if after else None
    scanned = remaining = 0
    for key, version, updated, link, body in db.execute(
        _scope(owner, q).execution_options(yield_per=8)
    ):
        scanned += 1
        weight, start = _span(body, versions)
        rank = weight, bool(link), updated, key
        if not weight or (boundary and rank >= boundary):
            continue
        remaining += 1
        item = Slot(rank, version, link, start)
        if len(heap) < TRACE_LIMIT:
            heappush(heap, item)
        else:
            heappushpop(heap, item)
    return scanned, remaining, sorted(heap, reverse=True)


def _candidate(db, owner, query, slot):
    _, linked, _, key = slot.rank
    current = db.execute(_scope(owner, query).where(Entry.id == key)).one_or_none()
    if not current or current.version != slot.version or current[3] != slot.link:
        raise conflict()
    proof = provenance.evidence(db, owner, key, version=slot.version)
    if (
        proof.body.kind != "original"
        or not proof.body.edition_id
        or not any(o.relation == "supports" for o in proof.sources)
    ):
        return None
    row = db.get(Entry, key)
    state = "local_only"
    if row.category in ("report", "competitor", "investigation"):
        try:
            topic_signal.binding(row.body)
        except ValueError:
            pass
        else:
            state = "ready" if linked else "unlinked"
    quote = row.body[slot.start : slot.start + WIDTH]
    return spec.Candidate(
        id=key,
        version=row.version,
        edition_id=proof.body.edition_id,
        linked=linked,
        state=state,
        title=row.edits.get("title", row.title),
        quote=quote,
        start=slot.start,
        end=slot.start + len(quote),
    )


def read(factory, owner, query, now):
    selected = []
    with factory() as db:
        db.connection().exec_driver_sql("BEGIN")
        data = _context(db, owner, query, now)
        versions = topic_planner.retrieval_versions(data["projects"][0]["saved"])
        scanned, remaining, ranked = _rank(db, owner, query, versions)
        cursor = None
        for index, slot in enumerate(ranked, 1):
            candidate = _candidate(db, owner, query, slot)
            if candidate:
                selected.append((slot, candidate))
            if len(selected) == query.limit or index == TRACE_LIMIT:
                if index < remaining:
                    score, linked, updated, key = slot.rank
                    cursor = spec.Cursor(score=score, linked=linked, updated_at=updated, id=key)
                break
    # Re-open instead of extending the read transaction across the return.
    with factory() as db:
        db.connection().exec_driver_sql("BEGIN")
        if _context(db, owner, query, now) != data:
            raise conflict()
        for slot, expected in selected:
            if _candidate(db, owner, query, slot) != expected:
                raise conflict()
    return spec.Page(
        project_id=query.project_id,
        project_version=query.project_version,
        scanned=scanned,
        items=[c for _, c in selected],
        next_cursor=cursor,
        more_possible=cursor is not None,
    )
