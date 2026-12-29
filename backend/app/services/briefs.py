"""Asia/Shanghai issues. The scheduler is the only publisher. HTTP reads never run it."""

from collections import defaultdict
from datetime import datetime, timedelta

from sqlalchemy import case, func, literal_column, or_, select

from app.core.errors import AppError
from app.models.briefs import BriefClock, Issue, IssueLine
from app.models.library import Edition, Entry, Origin, Project, ProjectEvent, Proposal, SyncRun, now_ms
from app.repositories.audit import log
from app.repositories.owned import writing
from app.schemas.briefs import Action, IssueTime, Reading, ReadingItem
from app.services import preferences, press
from app.services.library import effective, excerpt, reading_answer
from app.services.provenance import supports_body
from app.services.research import SHANGHAI
from app.services.research_visibility import eligible

PAGE = 20
HISTORY_PAGE = 14
CATCH_UP_MS = 60_000


def boundary(stamp: int, *, following=False) -> int:
    """Last cutoff <= stamp or first cutoff strictly > stamp. Never use the OS timezone."""
    local = datetime.fromtimestamp(stamp / 1000, SHANGHAI)
    noon = local.replace(hour=12, minute=0, second=0, microsecond=0)
    evening = noon.replace(hour=18)
    if local < noon:
        value = noon if following else evening - timedelta(days=1)
    elif local < evening:
        value = evening if following else noon
    else:
        value = noon + timedelta(days=1) if following else evening
    return int(value.timestamp()) * 1000


def issue_time(issue):
    if issue is None:
        return None
    return IssueTime(
        kind="noon" if datetime.fromtimestamp(issue.cutoff / 1000, SHANGHAI).hour == 12 else "evening",
        cutoff=issue.cutoff,
        start_at=boundary(issue.cutoff - 1),
        created_at=issue.created_at,
        catch_up=issue.created_at - issue.cutoff >= CATCH_UP_MS,
    )


def relevant_versions(owner, start, end):
    # Pick the last version per entry in this half-open interval. A second copy, a favourite
    # or an unrelated project link does not create a new edition. rowid breaks millisecond ties.
    ready = func.max(Entry.published_at, Edition.created_at)
    return (
        select(
            Edition.id.label("id"),
            Edition.entry_id,
            ready.label("ready"),
            func.row_number()
            .over(
                partition_by=Edition.entry_id,
                order_by=(Edition.created_at.desc(), literal_column("library_versions.rowid").desc()),
            )
            .label("rank"),
        )
        .join(Entry, Entry.id == Edition.entry_id)
        .where(
            Edition.owner_id == owner,
            Entry.owner_id == owner,
            Edition.created_at < end,
            Entry.published_at < end,
            # A daily original remains searchable, but its individual articles are already below.
            ~select(Origin.id)
            .where(Origin.owner_id == owner, Origin.entry_id == Entry.id, Origin.kind == "grok_daily")
            .exists(),
            or_(Edition.created_at >= start, Entry.published_at >= start),
        )
        .subquery()
    )


def version_query(owner, start, end, options=None):
    rows = relevant_versions(owner, start, end)
    order = preferences.order(options, Edition.title, func.substr(Edition.body, 1, 2500))
    # Decide only after ranking. A withdrawn answer cannot reveal an older
    # eligible version of the same question in the same time window.
    query = (
        select(rows.c.id)
        .join(Edition, Edition.id == rows.c.id)
        .where(
            rows.c.rank == 1,
            Edition.owner_id == owner,
            eligible(Edition.category, Edition.title, Edition.body),
        )
    )
    return query.order_by(*order, rows.c.ready.desc(), rows.c.id)


def project_ids(db, owner, as_of):
    ranked = (
        select(
            ProjectEvent.id,
            func.json_extract(ProjectEvent.current, "$.state").label("state"),
            func.row_number()
            .over(
                partition_by=ProjectEvent.project_id,
                order_by=(
                    ProjectEvent.created_at.desc(),
                    literal_column("project_events.rowid").desc(),
                ),
            )
            .label("rank"),
        )
        .join(Project, Project.id == ProjectEvent.project_id)
        .where(
            ProjectEvent.owner_id == owner,
            Project.owner_id == owner,
            ProjectEvent.created_at <= as_of,
            ProjectEvent.action.not_in(("ignored", "corroborated")),
        )
        .subquery()
    )
    return list(db.scalars(select(ranked.c.id).where(ranked.c.rank == 1, ranked.c.state == "active")))


def project_actions(db, owner, event_ids, start, near=()):
    if not event_ids:
        return []
    events = db.scalars(
        select(ProjectEvent)
        .join(Project, Project.id == ProjectEvent.project_id)
        .where(
            ProjectEvent.owner_id == owner, Project.owner_id == owner, ProjectEvent.id.in_(event_ids)
        )
    )
    actions = []
    for event in events:
        data = event.current
        if data["state"] != "active":
            continue
        actions.append(
            Action(
                name=data["name"],
                stage=data["stage"],
                next_step=data["next_step"],
                risk=data["risk"],
                due=data["due"],
                confirmed_at=event.created_at,
                near=event.id in near,
                changed=event.created_at > start and event.current != event.previous,
            )
        )
    return sorted(actions, key=lambda item: (item.due is None, item.due or "", item.name))


def status(db, owner, as_of, event_ids=None):
    # Count only projects reviewable in the same snapshot as the action list.
    # A later pause or restart must not affect a delayed issue.
    if event_ids is None:
        event_ids = project_ids(db, owner, as_of)
    active = select(ProjectEvent.project_id).where(
        ProjectEvent.owner_id == owner, ProjectEvent.id.in_(event_ids)
    )
    # The digest includes the project and its entire proposed field set.
    # A later update cannot establish what was identical at an earlier cutoff.
    group = case((Proposal.updated_at > as_of, Proposal.id), else_=Proposal.digest)
    pending = db.scalar(
        select(func.count(group.distinct()))
        .select_from(Proposal)
        .where(
            Proposal.owner_id == owner,
            Proposal.project_id.in_(active),
            Proposal.created_at <= as_of,
            or_(Proposal.state == "pending", Proposal.updated_at > as_of),
        )
    )
    synced = db.scalar(
        select(func.max(SyncRun.finished_at)).where(
            SyncRun.owner_id == owner, SyncRun.state == "done", SyncRun.finished_at <= as_of
        )
    )
    runs = (
        select(
            SyncRun.state,
            func.row_number()
            .over(
                partition_by=SyncRun.source_id,
                order_by=(SyncRun.created_at.desc(), literal_column("rowid").desc()),
            )
            .label("rank"),
        )
        .where(
            SyncRun.owner_id == owner,
            SyncRun.created_at <= as_of,
            SyncRun.finished_at <= as_of,
        )
        .subquery()
    )
    gaps = db.scalar(
        select(func.count())
        .select_from(runs)
        .where(runs.c.rank == 1, runs.c.state.in_(("failed", "partial", "interrupted")))
    )
    return pending, gaps, synced


def write_issue(db, owner, cutoff, at):
    start = boundary(cutoff - 1)
    events = project_ids(db, owner, cutoff)
    pending, gaps, synced = status(db, owner, cutoff, events)
    issue = Issue(
        owner_id=owner,
        cutoff=cutoff,
        created_at=at,
        pending=pending,
        incomplete=gaps,
        synced_at=synced,
    )
    db.add(issue)
    db.flush()
    options = preferences.current(db, owner, cutoff)
    press.freeze(db, owner, issue, start, events, options)
    for position, event in enumerate(events):
        db.add(
            IssueLine(
                owner_id=owner,
                created_at=at,
                issue_id=issue.id,
                position=position,
                kind="project",
                event_id=event,
            )
        )
    # Only IDs are processed. The same SQL projection powers live and scheduled readings.
    for position, edition in enumerate(db.scalars(version_query(owner, start, cutoff, options))):
        db.add(
            IssueLine(
                owner_id=owner,
                created_at=at,
                issue_id=issue.id,
                position=position,
                kind="entry",
                edition_id=edition,
            )
        )
    log(db, owner, "brief", "catch_up" if at - cutoff >= CATCH_UP_MS else "published", issue.id)


def initial_cutoff(db, owner, now):
    # On upgrade include unscheduled local history. Never infer missed days from an imported
    # document's original publication date. A fresh instance starts at the next boundary.
    starts = [now]
    for model in (Edition, ProjectEvent):
        stamp = db.scalar(select(func.min(model.created_at)).where(model.owner_id == owner))
        if stamp is not None:
            starts.append(stamp)
    return boundary(min(starts) - 1, following=True)


def publish_due(factory, owner, now=None, *, limit=16):
    """One short transaction per issue; the cursor survives a crash between issues."""
    at = now_ms() if now is None else now
    statement = select(BriefClock).where(BriefClock.owner_id == owner)
    with factory() as db:
        cursor = db.scalar(statement)
        if cursor and cursor.next_at > at:
            return 0
    count = 0
    for _ in range(limit):
        with writing(factory) as db:
            cursor = db.scalar(statement)
            if cursor is None:
                cursor = BriefClock(
                    owner_id=owner, created_at=at, next_at=initial_cutoff(db, owner, at)
                )
                db.add(cursor)
            if cursor.next_at > at:
                break
            cutoff = cursor.next_at
            write_issue(db, owner, cutoff, now_ms() if now is None else at)
            cursor.next_at = boundary(cutoff, following=True)
            count += 1
            if cursor.next_at > at:
                break
    return count


def reading_items(db, owner, ids, start, end, *, legacy_receipts=False):
    """Render at read time. Physical deletion nulls the link, a later correction hides old text."""
    if not ids:
        return []
    matches = db.execute(
        select(Edition.id, Edition.entry_id, Edition.created_at, Edition.reason, Entry)
        .join(Entry, Entry.id == Edition.entry_id)
        .where(Entry.owner_id == owner, Edition.owner_id == owner, Edition.id.in_(ids))
    )
    lookup = {row.id: row for row in matches}
    keys = [row.entry_id for row in lookup.values()]
    latest = {}
    for key, version in db.execute(
        select(Edition.entry_id, Edition.id)
        .where(Edition.owner_id == owner, Edition.entry_id.in_(keys))
        .order_by(Edition.created_at, literal_column("rowid"))
    ):
        latest[key] = version
    # An issue points at a version, not the full chain of files ever received.
    # Keep the lookup batched and never load old version bodies into the brief.
    visible = {key: lookup[version].Entry for key, version in latest.items() if version in lookup}
    # One representative per kind and content is sufficient. Filter by
    # cutoff first, so a later copy cannot supply the evidence for this issue.
    witnesses = (
        select(func.min(Origin.id))
        .where(
            Origin.owner_id == owner,
            Origin.entry_id.in_(tuple(visible)),
            Origin.created_at < end,
        )
        .group_by(Origin.entry_id, Origin.kind, Origin.digest)
    )
    sources = defaultdict(set)
    for origin in db.scalars(select(Origin).where(Origin.owner_id == owner, Origin.id.in_(witnesses))):
        kinds = sources[origin.entry_id]
        if legacy_receipts:
            # 0006's field names the channels on file at this cutoff. It did
            # not identify an exact quotation or the author of a manual edit.
            # This path belongs only to the original legacy issue contract.
            kinds.add(origin.kind)
            continue
        entry = visible[origin.entry_id]
        # For an original unanswered question the channel identifies where
        # the *question* was received. It cannot support a non-existent answer.
        question_origin = (
            entry.category == "question"
            and not entry.body
            and bool(entry.missing)
            and "title" not in entry.edits
            and "body" not in entry.edits
            and origin.digest == entry.digest
        )
        if origin.kind not in kinds and (question_origin or supports_body(entry, origin)):
            kinds.add(origin.kind)
    items = []
    for version in ids:
        row = lookup.get(version)
        if row is None:
            items.append(ReadingItem(state="withdrawn"))
        elif latest[row.entry_id] != version:
            items.append(ReadingItem(state="corrected"))
        else:
            data = effective(row.Entry)
            # A new import can change the source while the owner's text still
            # wins. A tag, category or favourite alone does not replace text.
            personal = "body" in row.Entry.edits or "title" in row.Entry.edits
            channel = sources[row.entry_id]
            # Keep the old device contract exact. A status token in an older
            # record is not an excerpt or a conclusion for current readers.
            body = data["body"]
            if not legacy_receipts:
                body, _ = reading_answer(data, row.Entry.missing)
            items.append(
                ReadingItem(
                    state="available",
                    title=data["title"],
                    category=data["category"],
                    excerpt=excerpt(body, ""),
                    missing=not bool(body),
                    published_at=row.Entry.published_at,
                    received_at=row.created_at,
                    late=row.reason == "import" and row.Entry.published_at < start,
                    sources=sorted(channel),
                    revision="manual" if personal and not legacy_receipts else row.reason,
                )
            )
    return items


def reading(
    db,
    owner,
    *,
    cutoff=None,
    before=None,
    offset=0,
    news_offset=0,
    now=None,
    local_review=False,
    legacy_receipts=False,
    news_refs=None,
):
    """Pure read in one SQLite snapshot, including authorization by the calling API."""
    at = now_ms() if now is None else now
    issues = (
        select(Issue).where(Issue.owner_id == owner, Issue.cutoff <= at).order_by(Issue.cutoff.desc())
    )
    latest = db.scalar(issues.limit(1))
    history = list(
        db.scalars((issues.where(Issue.cutoff < before) if before else issues).limit(HISTORY_PAGE + 1))
    )
    next_due = db.scalar(select(BriefClock.next_at).where(BriefClock.owner_id == owner))
    last_success = db.scalar(
        select(func.max(SyncRun.finished_at)).where(
            SyncRun.owner_id == owner, SyncRun.state == "done", SyncRun.finished_at <= at
        )
    )
    options = None
    if cutoff is not None:
        issue = db.scalar(issues.where(Issue.cutoff == cutoff))
        if issue is None:
            raise AppError("issue_not_found", "这期简报尚未生成或不可用。", 404)
        start, end = boundary(cutoff - 1), cutoff
        filters = [IssueLine.owner_id == owner, IssueLine.issue_id == issue.id]
        event_ids = list(
            db.scalars(select(IssueLine.event_id).where(*filters, IssueLine.kind == "project"))
        )
        versions = (
            select(IssueLine.edition_id)
            .where(*filters, IssueLine.kind == "entry")
            .order_by(IssueLine.position)
        )
        pending, gaps, synced = issue.pending, issue.incomplete, issue.synced_at
    else:
        issue = None
        start, end = boundary(at), at + 1
        event_ids = project_ids(db, owner, at)
        options = preferences.current(db, owner, at)
        versions = version_query(owner, start, end, options)
        pending, gaps, synced = status(db, owner, at, event_ids)
    total = db.scalar(select(func.count()).select_from(versions.order_by(None).subquery()))
    selected = list(db.scalars(versions.offset(offset).limit(PAGE)))
    news, news_total, near = press.projection(
        db,
        owner,
        start,
        end,
        issue,
        event_ids,
        options,
        news_offset,
        local_review=local_review,
        legacy_receipts=legacy_receipts,
        news_refs=news_refs,
    )
    return Reading(
        as_of=at,
        start_at=start,
        next_at=boundary(at, following=True),
        generating=next_due is not None and next_due <= at,
        last_success=last_success,
        latest=issue_time(latest),
        history=[issue_time(row) for row in history[:HISTORY_PAGE]],
        more_history=len(history) > HISTORY_PAGE,
        issue=issue_time(issue),
        synced_at=synced,
        incomplete=gaps,
        pending=pending,
        actions=project_actions(db, owner, event_ids, start, near),
        news=news,
        news_total=news_total,
        news_offset=news_offset,
        items=reading_items(db, owner, selected, start, end, legacy_receipts=legacy_receipts),
        offset=offset,
        total=total,
    )
