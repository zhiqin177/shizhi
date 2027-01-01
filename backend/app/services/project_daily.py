"""An owner-scoped schedule and status view. No path access, progress writes or follow decisions."""

from sqlalchemy import select

from app.models.project_index import ProjectBinding, ProjectRoot, ProjectSighting
from app.repositories.owned import all_for, owned
from app.schemas import project_daily as spec
from app.services import project_index


def _root(row):
    mode = "manual" if not row.automatic else "daily" if row.daily_at is not None else "interval"
    return spec.ProjectDailyRoot(
        id=row.id,
        version=row.version,
        mode=mode,
        at=row.daily_at if mode == "daily" else None,
        checked_at=row.checked_at,
        attempted_at=row.attempted_at if row.attempted_at is not None else row.checked_at,
        next_check=row.next_check if row.automatic else None,
        issue=project_index.ISSUES.get(row.issue) if row.issue != "project_overlap" else None,
        pending_count=0,
        activities=[],
    )


def _activity(root, row):
    # A failed attempt retains last good sightings for review but proves no current activity.
    if root.issue:
        kind = "unknown"
    elif not row.present:
        kind = "missing"
    elif row.source_changed is None:
        kind = "unknown"
    else:
        kind = "changed" if row.source_changed else "unchanged"
    return spec.ProjectSourceActivity(
        project_id=row.project_id,
        activity=kind,
        latest_at=row.latest_at if row.present and not root.issue else None,
    )


def listing(db, owner) -> spec.Status:
    granted = sorted(all_for(db, ProjectRoot, owner), key=lambda r: (-r.created_at, r.id))
    roots = {row.id: _root(row) for row in granted}
    # Only a successful check after enrollment can report new arrivals.
    # Initial unchecked items remain in the pending list without repeated "new" alerts.
    checked = {r.id: r.checked_at for r in granted if not r.issue and r.checked_at > r.created_at}
    arrivals = []
    if not roots:
        return spec.Status(roots=[], new_entry_ids=[])
    followed = project_index.followed_ids(db, owner)
    rows = (
        select(
            ProjectSighting.id,
            ProjectSighting.created_at,
            ProjectSighting.root_id,
            ProjectSighting.present,
            ProjectSighting.ignored,
            ProjectSighting.source_changed,
            ProjectSighting.latest_at,
            ProjectBinding.project_id,
        )
        .outerjoin(
            ProjectBinding,
            (ProjectBinding.owner_id == owner) & (ProjectBinding.identity == ProjectSighting.identity),
        )
        .where(
            ProjectSighting.owner_id == owner,
            ProjectSighting.root_id.in_(roots),
            ProjectBinding.project_id.is_not(None)
            | (ProjectSighting.present.is_(True) & ProjectSighting.ignored.is_(False)),
        )
        .order_by(ProjectBinding.project_id)
    )
    for row in db.execute(rows):
        root = roots[row.root_id]
        if row.project_id in followed:
            root.activities.append(_activity(root, row))
        elif row.project_id is None and row.present and not row.ignored:
            root.pending_count += 1
            if checked.get(row.root_id) == row.created_at:
                arrivals.append(row.id)
    return spec.Status(roots=list(roots.values()), new_entry_ids=sorted(arrivals))


def schedule(db, owner, key, data: spec.Schedule, now: int) -> spec.Status:
    """The caller owns the writer transaction, session recheck and cancellation after commit."""
    root = owned(db, ProjectRoot, owner, key, data.version)
    project_index.schedule(db, root, data.at is not None, now, daily_at=data.at)
    db.flush()
    return listing(db, owner)


def schedule_group(db, owner, data: spec.WorkspaceSchedules, now: int):
    changed = []
    for item in data.items:
        root = owned(db, ProjectRoot, owner, item.id, item.version)
        automatic = item.at is not None
        daily_at = None if item.at == "interval" else item.at
        if (root.automatic, root.daily_at) == (automatic, daily_at):
            continue
        project_index.schedule(db, root, automatic, now, daily_at=daily_at)
        changed.append(root.id)
    db.flush()
    return listing(db, owner), changed
