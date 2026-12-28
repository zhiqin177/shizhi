"""Local reading shelf. Keep proposed progress separate from the confirmed timeline."""

from datetime import datetime

from sqlalchemy import and_, func, literal_column, select, tuple_

from app.core.errors import AppError, conflict
from app.models.companion import ReadingPlace
from app.models.library import Project, ProjectEvent
from app.models.reading import FavoriteRun
from app.models.reading_index import ProjectIntro, Visit
from app.repositories.owned import owned
from app.schemas import reading_index as spec
from app.schemas.library import History, Review
from app.services import companion, projects, reading_feed
from app.services.research import SHANGHAI, digest

# Independent owner decisions are not inferred from recent work, an accepted
# suggestion, a version number, or a follow. Legacy completion/reopen still count.
_STATUS = {
    "status_working": "working",
    "status_settled": "settled",
    "status_finished": "finished",
    "completed": "finished",
    "active": None,
}


def _statuses(db, owner, key=None):
    # Do not use the current timeline page: a decision can predate every visible event.
    query = select(
        ProjectEvent.project_id,
        ProjectEvent.action,
        func.row_number()
        .over(
            partition_by=ProjectEvent.project_id, order_by=literal_column("project_events.rowid").desc()
        )
        .label("rank"),
    ).where(ProjectEvent.owner_id == owner, ProjectEvent.action.in_(_STATUS))
    if key:
        query = query.where(ProjectEvent.project_id == key)
    latest = query.subquery().c
    return {
        k: _STATUS[action]
        for k, action in db.execute(select(latest.project_id, latest.action).where(latest.rank == 1))
    }


def _status(db, owner, key):
    return _statuses(db, owner, key).get(key)


def _flags(card, status):
    return {
        "following": card.state in ("active", "completed"),
        "recorded_status": "finished" if card.state == "completed" else status,
    }


def _summary(card, intro, status=None):
    return spec.ReadingSummary(
        **card.model_dump(),
        **_flags(card, status),
        intro=intro.intro if intro else "",
        intro_version=intro.version if intro else 0,
    )


def listing(db, owner, now):
    cards = projects.listing(db, owner, at=now)
    intros = {i.project_id: i for i in db.scalars(select(ProjectIntro).filter_by(owner_id=owner))}
    statuses = _statuses(db, owner)
    return spec.Portfolio(
        today=cards.today,
        projects=[_summary(c, intros.get(c.id), statuses.get(c.id)) for c in cards.projects],
    )


def _intro(db, owner, key):
    return db.scalar(select(ProjectIntro).filter_by(owner_id=owner, project_id=key))


def describe(db, owner, key, data, now):
    row = owned(db, Project, owner, key, data.project_version)
    projects.check_fields({"intro": data.intro})
    saved = _intro(db, owner, key)
    if (saved.version if saved else 0) != data.intro_version:
        raise conflict()
    if data.intro != (saved.intro if saved else ""):
        from app.services.phone_scope import withdraw_project_summaries

        withdraw_project_summaries(db, owner, key)
    if not saved and data.intro:
        saved = ProjectIntro(owner_id=owner, project_id=key, intro=data.intro)
        db.add(saved)
    elif saved and saved.intro != data.intro:
        saved.intro = data.intro
        saved.touch()
    db.flush()
    today = datetime.fromtimestamp(now / 1000, SHANGHAI).date()
    return _summary(projects.cards(db, owner, [row], today)[0], saved, _status(db, owner, key))


def timeline(db, owner, key, data, now):
    detail = projects.detail(db, owner, key)
    info = detail.model_dump(exclude={"events", "changes"})
    info["bucket"] = projects.bucket(
        detail.state,
        info["due"].isoformat() if info["due"] else None,
        datetime.fromtimestamp(now / 1000, SHANGHAI).date(),
        projects.preferences.horizon(projects.preferences.current(db, owner)),
    )
    info["intro"] = ""
    info["intro_version"] = 0
    intro = _intro(db, owner, key)
    if intro:
        info.update(intro=intro.intro, intro_version=intro.version)
    # SQLite serializes writers; rowid preserves order for equal timestamps.
    order = literal_column("project_events.rowid")
    query = select(ProjectEvent).filter_by(owner_id=owner, project_id=key)
    if data.before:
        point = db.execute(
            query.where(ProjectEvent.id == data.before).with_only_columns(
                ProjectEvent.created_at, order
            )
        ).first()
        if point is None:
            raise conflict()
        query = query.where(tuple_(ProjectEvent.created_at, order) < tuple(point))
    rows = list(
        db.scalars(query.order_by(ProjectEvent.created_at.desc(), order.desc()).limit(data.limit + 1))
    )
    return spec.ReadingTimeline(
        project=spec.ReadingSummary(**info, **_flags(detail, _status(db, owner, key))),
        scope_versions=_scope_versions(detail, detail.changes),
        changes=detail.changes,
        events=[History.model_validate(ev, from_attributes=True) for ev in rows[: data.limit]],
        next_before=rows[data.limit - 1].id if len(rows) > data.limit else None,
    )


def _scope_versions(row, changes):
    # An incoming opinion need not change Project.version. Bind manual edits as
    # well as accept/ignore to the suggestions and evidence the reader saw.
    return {
        scope: digest(
            "reading-project-choice-v1",
            row.id,
            row.version,
            scope,
            sorted(
                (c.id, c.version) for c in changes if any(projects.in_scope(k, scope) for k in c.fields)
            ),
        )
        for scope in ("progress", "due")
    }


def _save_decision(db, row, previous, action, fields=None):
    proof = projects.manual_evidence()
    if fields:
        projects.check_fields(fields)
        projects.change_fields(row, fields, proof)
        if projects.snapshot(row) == previous:
            raise AppError("no_change", "项目内容没有变化。", 422)
        projects.close_applied(db, row)
    projects.stop_if_inactive(db, row)
    row.touch()
    projects.event(db, row, action, previous, proof)
    db.flush()


def decide(db, owner, key, data, now):
    row = owned(db, Project, owner, key, data.version)
    previous = projects.snapshot(row)
    flags = _flags(row, _status(db, owner, key))
    if data.action == "follow":
        if data.following == flags["following"]:
            raise conflict()
        # A stopped project retains its owner decision. Following it again never
        # restarts any source or reopens a finished project.
        if data.following:
            projects.require_folder(db, owner, key)
            row.state = "completed" if flags["recorded_status"] == "finished" else "active"
        else:
            row.state = "paused"
        _save_decision(db, row, previous, "follow" if data.following else "unfollow")
    elif not flags["following"]:
        raise AppError("not_followed", "请先选择跟进项目。", 409)
    elif data.action == "status":
        if data.status == flags["recorded_status"]:
            raise conflict()
        if data.status != "finished":
            projects.require_folder(db, owner, key)
        row.state = "completed" if data.status == "finished" else "active"
        _save_decision(db, row, previous, "status_" + data.status)
    else:
        views = projects.pending_views(db, owner, key)
        versions = _scope_versions(row, [c for c, _ in views.values()])
        if data.scope_version != versions[data.scope]:
            raise conflict()
        if data.action == "record":
            fields = data.progress.model_dump(mode="json", exclude_unset=True)
            _save_decision(db, row, previous, data.scope + "_recorded", fields)
        else:
            if data.change_id not in views:
                raise conflict()
            review = Review(
                action=data.action,
                version=views[data.change_id][0].version,
                project_version=data.version,
                confirm=data.confirm,
                progress=data.progress if data.action == "edit" else None,
            )
            projects.review(db, owner, data.change_id, review, scope=data.scope)
    return timeline(db, owner, key, spec.ReadingPage(), now)


def _visits(owner):
    # Match the saved-selection exception in reading.current, without fetching
    # a run per entry. It is read-only and never relaxes mark's version checks.
    return (
        select(Visit, FavoriteRun.end_version)
        .outerjoin(
            FavoriteRun,
            and_(
                FavoriteRun.owner_id == Visit.owner_id,
                FavoriteRun.entry_id == Visit.entry_id,
                FavoriteRun.start_version <= Visit.source_version,
                Visit.source_version < FavoriteRun.end_version,
            ),
        )
        .where(Visit.owner_id == owner)
    )


def _changed(visit, item, favorite_end):
    return item.version not in (visit.source_version, favorite_end)


def _visit(row, item, favorite_end=None):
    changed = _changed(row, item, favorite_end)
    return spec.Seen(
        id=row.id,
        version=row.version,
        item=item,
        changed=changed,
        position=0 if changed else row.position,
        updated_at=row.updated_at,
    )


def mark(db, owner, data, now):
    item = reading_feed.current(db, owner, data.key, now)
    if not item or item.version != data.source_version:
        raise conflict()
    kind, key = data.key.split(":")
    params = {kind + "_id": key, "owner_id": owner}
    row = db.scalar(select(Visit).filter_by(**params))
    if data.visit_version != (row.version if row else 0):
        raise conflict()
    if not row:
        row = Visit(**params)
        db.add(row)
    else:
        row.touch()
    row.position = data.position
    row.source_version = data.source_version
    db.flush()
    return _visit(row, item)


def history(db, owner, data, now):
    query = _visits(owner)
    if data.before:
        row = owned(db, Visit, owner, data.before)
        query = query.where(tuple_(Visit.updated_at, Visit.id) < (row.updated_at, row.id))
    rows = db.execute(
        query.order_by(Visit.updated_at.desc(), Visit.id.desc()).limit(data.limit + 1)
    ).all()
    page = rows[: data.limit]
    cards = reading_feed.current_many(db, owner, [v.key for v, _ in page], now) if page else {}
    return spec.Footprints(
        items=[_visit(v, cards[v.key], end) for v, end in page if v.key in cards],
        next_before=page[-1][0].id if len(rows) > data.limit else None,
    )


def locate(db, owner, data, now):
    """Resolve an older item directly. Never seek a revised source using the old offsets."""
    item = reading_feed.current(db, owner, data.key, now)
    if not item or data.source_version is not None and item.version != data.source_version:
        raise conflict()
    kind, key = data.key.split(":")
    target = Visit.entry_id if kind == "entry" else Visit.article_id
    visit, favorite_end = db.execute(_visits(owner).where(target == key)).one_or_none() or (None, None)
    changed = visit is not None and _changed(visit, item, favorite_end)
    place = pin = None
    if kind == "entry":
        place = db.scalar(select(ReadingPlace).filter_by(owner_id=owner, entry_id=key))
        if place:
            try:
                pin = companion.resume(db, owner, place.id, place.version, 64).pin
            except AppError as exc:
                if exc.status not in (404, 409, 422):
                    raise
    return spec.ReadingLocation(
        key=data.key,
        source_version=item.version,
        visit_id=visit.id if visit else None,
        visit_version=visit.version if visit else 0,
        visit_changed=changed,
        position=visit.position if visit and not changed else 0,
        previous_id=place.id if place else None,
        previous_version=place.version if place else None,
        place_changed=place is not None and pin is None,
        pin=pin,
    )
