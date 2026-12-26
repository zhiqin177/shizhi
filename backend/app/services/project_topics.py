"""Generate local research questions from accepted fields. No external tools or writes."""

from collections import defaultdict
from datetime import datetime

from sqlalchemy import case, func, inspect, select

from app.core.errors import AppError, conflict, unavailable
from app.models.library import Entry, Project, ProjectLink, Proposal
from app.models.workspace import WorkspaceLink
from app.repositories.owned import owned
from app.schemas.project_topics import Reference, ReferenceQuery, TopicPage, TopicQuery
from app.schemas.retrieval import Retrieve
from app.services import library, preferences, provenance, retrieval, topic_review
from app.services.projects import FIELDS
from app.services.research import SHANGHAI
from app.services.topic_frontier import frontier
from app.services.topic_planner import plan_topics, search_terms

MAX_TERMS = 2
HITS = 4


def _confirmed_due(owner, linked):
    """Resolve ordering before pagination. Clearing a date is a proposal too."""
    proposed = func.coalesce(func.json_extract(Proposal.fields, "$.due"), "")
    conflicts = (
        select(Proposal.project_id)
        .where(
            Proposal.owner_id == owner,
            Proposal.state == "pending",
            func.json_type(Proposal.fields, "$.due").is_not(None),
        )
        .group_by(Proposal.project_id)
        .having(func.count(proposed.distinct()) > 1)
    )
    disputed = Project.id.in_(conflicts)
    if linked:
        changes = func.json_each(WorkspaceLink.facts, "$.conflicts").table_valued("value")
        conflicts = select(WorkspaceLink.project_id).where(
            WorkspaceLink.owner_id == owner,
            select(changes.c.value).where(changes.c.value == "due").correlate(WorkspaceLink).exists(),
        )
        disputed = disputed | Project.id.in_(conflicts)
    return case((disputed, None), else_=Project.due)


def _snapshot(db, owner, query, now):
    today = datetime.fromtimestamp(now / 1000, SHANGHAI).date().isoformat()
    horizon = preferences.horizon(preferences.current(db, owner))
    where = [Project.owner_id == owner, Project.state == "active"]
    if query.project_id:
        owned(db, Project, owner, query.project_id, query.project_version)
        where.append(Project.id == query.project_id)
    # The optional workspace trial stores a link in its own database. Never open
    # another database or equate a workspace name, session or area id to a project.
    linked = inspect(db.connection()).has_table(WorkspaceLink.__tablename__)
    if linked:
        where.append(
            ~select(WorkspaceLink.id)
            .where(
                WorkspaceLink.owner_id == owner,
                WorkspaceLink.project_id == Project.id,
                (WorkspaceLink.mode != "current") | WorkspaceLink.hidden | (WorkspaceLink.error != ""),
            )
            .exists()
        )
    total = db.scalar(select(func.count()).select_from(Project).where(*where))
    if not total and query.project_id:
        raise AppError("not_active", "当前项目未在跟进中。", 409)
    rows = list(
        db.scalars(
            select(Project)
            .where(*where)
            .order_by(_confirmed_due(owner, linked).asc().nulls_last(), Project.id)
            .offset(query.offset)
            .limit(query.limit)
        )
    )
    ids = [p.id for p in rows]
    values = defaultdict(lambda: defaultdict(set))
    for key, changes in db.execute(
        select(Proposal.project_id, Proposal.fields).where(
            Proposal.owner_id == owner, Proposal.state == "pending", Proposal.project_id.in_(ids)
        )
    ):
        for field, value in changes.items():
            if field in FIELDS:
                values[key][field].add(value)
    flags = {}
    if linked:
        flags = {
            key: facts.get("conflicts", [])
            for key, facts in db.execute(
                select(WorkspaceLink.project_id, WorkspaceLink.facts).where(
                    WorkspaceLink.owner_id == owner, WorkspaceLink.project_id.in_(ids)
                )
            )
        }
    cards = []
    for p in rows:
        pending = values[p.id]
        conflicts = set(flags.get(p.id, [])) | {f for f, vs in pending.items() if len(vs) > 1}
        cards.append(
            {
                "id": p.id,
                "version": p.version,
                "name": p.name,
                "mode": "current",
                "status": "active",
                "saved": {f: getattr(p, f) for f in FIELDS if f not in conflicts},
                "facts": {"conflicts": sorted(conflicts)},
                "pending": [{"field": f} for f in sorted(pending)],
            }
        )
    return {"schema": "topics.v1", "today": today, "horizon_days": horizon, "projects": cards}, total


def _links(owner, pid):
    return (
        Entry.owner_id == owner,
        Entry.id.in_(
            select(ProjectLink.entry_id).where(
                ProjectLink.owner_id == owner, ProjectLink.project_id == pid
            )
        ),
    )


def _lookup(db, owner, card, subjects):
    """Find present terms in one SQL pass. Read only bounded ranked excerpts."""
    keys = [item["key"] for item in subjects]
    if not keys:
        return [], set()
    terms = list(dict.fromkeys(t for key in keys for t in search_terms(key)))
    scope = _links(owner, card["id"])
    body = func.lower(library.effective_body())
    counts = db.execute(
        select(*(func.max(func.instr(body, t.lower())) for t in terms)).where(*scope)
    ).one()
    present = {t for t, found in zip(terms, counts, strict=True) if found}
    context = " ".join(str(v or "") for v in card["saved"].values()).casefold()
    hits = {}
    limited = set()
    for key in keys:
        searches = sorted(
            (t for t in search_terms(key) if t in present), key=lambda t: t.casefold() not in context
        )
        if len(searches) > MAX_TERMS:
            limited.add(key)
        for term in searches[:MAX_TERMS]:
            page = retrieval.retrieve(db, owner, Retrieve(q=term, project_id=card["id"], limit=HITS))
            if page.total > len(page.items) or page.status == "clarify":
                limited.add(key)
            if page.status != "ok":
                continue
            for h in page.items:
                if h.kind == "result" and h.match in {"literal", "semantic", "both"}:
                    hits.setdefault((h.id, h.start, h.end), h)
    if not hits:
        return [], limited
    rows = {
        row.id: row
        for row in db.scalars(select(Entry).where(*scope, Entry.id.in_({h.id for h in hits.values()})))
    }
    materials = []
    for hit in hits.values():
        row = rows.get(hit.id)
        if row and not row.missing and row.version == hit.version:
            materials.append(
                {
                    "hit": hit.model_dump(),
                    "current": {
                        "id": row.id,
                        "version": row.version,
                        "project_ids": [card["id"]],
                        "body": library.effective(row)["body"],
                        "missing": row.missing,
                    },
                }
            )
    return materials, limited


def review_target(db, owner, ref, now):
    query = TopicQuery(project_id=ref.project_id, project_version=ref.project_version)
    data, _ = _snapshot(db, owner, query, now)
    plan = plan_topics(data)["projects"][0]
    if not any(t["key"] == "retrieval" for t in plan["topics"]):
        raise AppError("topic_unavailable", "当前项目没有待核对的检索选题。", 409)
    return topic_review.source(db, owner, ref)


def _reviewed(db, owner, data, card):
    # Only the retrieval topic may use decisions. Never expose this switch on the wire.
    approved, more = topic_review.approved(db, owner, card)
    if approved is None:
        return None
    review = plan_topics({**data, "materials": approved}, reviewed=True)["projects"][0]
    topic = next((t for t in review["topics"] if t["key"] == "retrieval"), None)
    if topic is None:
        raise conflict()
    # Only count supported originals for the requested technology version.
    by_id = {r["id"]: r for r in topic["materials"]}
    more = more or len(by_id) > topic_review.LIMIT
    topic["materials"] = [by_id[m["hit"]["id"]] for m in approved if m["hit"]["id"] in by_id][
        : topic_review.LIMIT
    ]
    titles = {m["hit"]["id"]: m["hit"]["title"] for m in approved}
    for ref in topic["materials"]:
        ref["title"] = titles[ref["id"]]
    topic["more_possible"] = more
    return topic


def _build(db, owner, snapshot, total, offset, highlights):
    projects = []
    for card in snapshot["projects"]:
        data = {**snapshot, "projects": [card]}
        first = plan_topics(data)
        if not first.get("projects"):
            raise unavailable()
        subjects = first["projects"][0]["topics"]
        checked = None
        if any(s["key"] == "retrieval" for s in subjects):
            checked = _reviewed(db, owner, data, card)
            if checked is not None:
                subjects = [s for s in subjects if s["key"] != "retrieval"]
        materials, limited = _lookup(db, owner, card, subjects)
        result = plan_topics({**data, "materials": materials}) if materials else first
        plan = result["projects"][0]
        titles = {m["hit"]["id"]: m["hit"]["title"] for m in materials}
        for topic in plan["topics"]:
            topic["more_possible"] = topic["key"] in limited
            for ref in topic["materials"]:
                ref["title"] = titles[ref["id"]]
        for i, topic in enumerate(plan["topics"]):
            if topic["key"] == "retrieval" and checked is not None:
                plan["topics"][i] = checked
        projects.append(
            {
                **plan,
                "name": card["name"],
                **{f: card["saved"].get(f, "") for f in ("stage", "risk", "next_step")},
            }
        )
    return TopicPage(
        today=snapshot["today"],
        horizon_days=snapshot["horizon_days"],
        total=total,
        offset=offset,
        projects=projects,
        breakthroughs=highlights,
    )


def _recheck(db, owner, page):
    """Veto outdated associations, editions, support or text even when only the link changed."""
    checked = set()
    for project in page.projects:
        for topic in project.topics:
            for ref in topic.materials:
                key = (project.id, ref.id, ref.version, ref.edition_id, ref.start, ref.end)
                if key in checked:
                    continue
                checked.add(key)
                row = db.scalar(select(Entry).where(*_links(owner, project.id), Entry.id == ref.id))
                if not row or row.version != ref.version or row.missing:
                    raise conflict()
                proof = provenance.evidence(db, owner, ref.id, version=ref.version)
                actual = library.effective(row)
                if (
                    proof.body.edition_id != ref.edition_id
                    or proof.body.kind != ref.kind
                    or actual["body"][ref.start : ref.end] != ref.quote
                    or actual["title"] != ref.title
                    or (
                        ref.kind == "original"
                        and not any(s.relation == "supports" for s in proof.sources)
                    )
                ):
                    raise conflict()


def read(factory, owner, query: TopicQuery, now, *, with_news=True) -> TopicPage:
    with factory() as db:
        db.connection().exec_driver_sql("BEGIN")
        snapshot, total = _snapshot(db, owner, query, now)
        highlights = frontier(db, owner, now) if with_news else []
        page = _build(db, owner, snapshot, total, query.offset, highlights)
    with factory() as db:
        db.connection().exec_driver_sql("BEGIN")
        if _snapshot(db, owner, query, now) != (snapshot, total):
            raise conflict()
        _recheck(db, owner, page)
        for card, project in zip(snapshot["projects"], page.projects, strict=True):
            for topic in project.topics:
                if topic.key == "retrieval":
                    checked = _reviewed(db, owner, {**snapshot, "projects": [card]}, card)
                    if checked is not None and checked != topic.model_dump():
                        raise conflict()
        if with_news and frontier(db, owner, now) != highlights:
            raise conflict()
    return page


def reference(factory, owner, query: ReferenceQuery, now) -> Reference:
    selected = TopicQuery(project_id=query.project_id, project_version=query.project_version)
    page = read(factory, owner, selected, now, with_news=False)
    for topic in page.projects[0].topics:
        if topic.key == query.key:
            for ref in topic.materials:
                if all(
                    getattr(ref, f) == getattr(query, f)
                    for f in ("id", "version", "edition_id", "start", "end")
                ):
                    return ref
    raise conflict()


def recheck_for_pin(db, owner, ref, now):
    """Close the gap between opening a topic and saving a new pin under the writer lock."""
    if ref.key != "retrieval":
        return
    data, _ = _snapshot(
        db, owner, TopicQuery(project_id=ref.project_id, project_version=ref.project_version), now
    )
    checked = _reviewed(db, owner, data, data["projects"][0])
    if checked is not None and not any(
        all(r[k] == getattr(ref, k) for k in ("id", "version", "edition_id", "start", "end"))
        for r in checked["materials"]
    ):
        raise conflict()
