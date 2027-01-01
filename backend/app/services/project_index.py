"""Local sightings are not projects. Only an explicit decision can bind one to a project."""

from collections import Counter, defaultdict
from pathlib import Path
from unicodedata import normalize

from sqlalchemy import func, select

from app.core.errors import AppError, conflict
from app.models.library import Project
from app.models.project_index import ProjectBinding, ProjectRoot, ProjectSighting
from app.repositories.audit import log
from app.repositories.owned import all_for, owned
from app.schemas import project_index as spec
from app.schemas.collection import Fixed
from app.schemas.library import ProjectCreate
from app.services import collection, projects
from app.services.project_bindings import Matches
from app.services.research import normalized
from app.tools.documents import private_text
from app.tools.project_inventory import display_name

INTERVAL = 30 * 60 * 1000
MAX_ROOTS = 12
ISSUES = {
    "project_root_changed": "原目录身份已改变，已停止自动检查。请移除原授权后重新选择。",
    "project_scan_limit": "本次超出检查范围，保留上次结果。请改选更具体的目录。",
    "invalid_path": "目录不可用，保留上次结果。请检查位置和权限。",
    "project_overlap": "有项目也在其他已选目录下，已跳过重复项。",
    "scan_failed": "本次未能完成检查，保留上次结果。请稍后重试。",
}


def _next_check(root, now):
    if root.automatic and root.daily_at is not None:
        # After a late wake-up, finish just one check and skip every elapsed slot.
        plan = Fixed(mode="fixed", days=list(range(1, 8)), times=[root.daily_at])
        return collection.upcoming(plan, now, count=1)[0]
    return now + INTERVAL


def followed_ids(db, owner):
    # Keep the reading portfolio's explicit following semantics, including finished projects.
    return set(
        db.scalars(
            select(Project.id).where(
                Project.owner_id == owner, Project.state.in_(("active", "completed"))
            )
        )
    )


def _source_changed(item, observation):
    if item is None or not item.present:
        return None
    if item.source_count != observation.source_count or (
        item.shape and observation.shape and item.shape != observation.shape
    ):
        return True
    if item.latest_at is None or observation.latest_at is None:
        return None
    return item.latest_at != observation.latest_at


def _safe_name(name):
    if private_text(name) or len(name) > 100 or "/" in name or "\\" in name or not name.strip():
        raise AppError("unsafe_content", "文件夹名称无法安全显示。", 422)
    return name.strip()


def _display_name(name):
    if private_text(name):
        return "名称已隐藏"
    return name


def _entry(item, matches):
    project_id = matches.identities.get(item.identity)
    state = (
        "missing"
        if not item.present
        else "linked"
        if project_id
        else "ignored"
        if item.ignored
        else "pending"
    )
    return spec.Entry(
        id=item.id,
        name=_display_name(item.name),
        state=state,
        strength=item.strength,
        signals=item.signals,
        source_count=item.source_count,
        latest_at=item.latest_at,
        project_id=project_id,
        possible_ids=matches.possible(item) if state == "pending" else [],
    )


def listing(db, owner):
    roots = list(all_for(db, ProjectRoot, owner))
    if not roots:
        return spec.Index(roots=[])
    matches = Matches(db, owner)
    entries = defaultdict(list)
    for item in all_for(db, ProjectSighting, owner):
        entries[item.root_id].append(_entry(item, matches))
    order = {"pending": 0, "linked": 1, "ignored": 2, "missing": 3}

    def rank(row):
        return (order[row.state], row.strength == "weak", normalized(row.name), row.id)

    return spec.Index(
        roots=[
            spec.Root(
                id=row.id,
                version=row.version,
                name=_display_name(row.name),
                automatic=row.automatic,
                checked_at=row.checked_at,
                issue=None if row.issue == "project_overlap" else ISSUES.get(row.issue),
                overlap=row.issue == "project_overlap",
                entries=sorted(entries[row.id], key=rank),
            )
            for row in sorted(roots, key=lambda r: (-r.created_at, r.id))
        ]
    )


def enroll(db, owner, location, result, automatic, now):
    roots = list(all_for(db, ProjectRoot, owner))
    if any(row.identity == result.identity or row.location == location for row in roots):
        raise AppError("project_duplicate", "这个目录已有授权，请直接检查或撤销后重选。", 409)
    if len(roots) >= MAX_ROOTS:
        raise AppError("project_scan_limit", "最多保留 12 个项目位置，请先移除不用的位置。", 422)
    name = _safe_name(normalize("NFC", Path(location).name))
    if private_text(location):
        raise AppError("invalid_path", "请重新选择项目目录。", 422)
    root = ProjectRoot(
        owner_id=owner,
        created_at=now,
        location=location,
        identity=result.identity,
        name=name,
        automatic=automatic,
        checked_at=now,
        next_check=now + INTERVAL,
    )
    db.add(root)
    db.flush()
    record(db, root, result, now, initial=True)
    log(db, owner, "project_index", "enroll_auto" if automatic else "enroll", root.id)


def record(db, root, result, now, *, initial=False):
    """Install one complete observation atomically. Missing is not a project state."""
    if result.identity != root.identity:
        raise AppError("project_root_changed", ISSUES["project_root_changed"], 409)
    owner = root.owner_id
    current = {
        i.identity: i for i in all_for(db, ProjectSighting, owner, ProjectSighting.root_id == root.id)
    }
    other = set(
        db.scalars(
            select(ProjectSighting.identity).where(
                ProjectSighting.owner_id == owner,
                ProjectSighting.root_id != root.id,
                ProjectSighting.present.is_(True),
            )
        )
    )
    bound = {b.identity: b for b in all_for(db, ProjectBinding, owner)}
    followed = followed_ids(db, owner) if bound else set()
    seen = set()
    overlap = False
    for found in result.entries:
        observation = found.observation
        identity = observation.identity
        if identity in other:
            overlap = True
            continue
        if identity in seen:
            continue
        seen.add(identity)
        item = current.get(identity)
        binding = bound.get(identity)
        changed = (
            _source_changed(item, observation) if binding and binding.project_id in followed else None
        )
        if not item:
            item = ProjectSighting(owner_id=owner, root_id=root.id, identity=identity, created_at=now)
            db.add(item)
        item.source_changed = changed
        item.present = True
        item.name = _safe_name(found.name)
        item.location = found.location
        item.strength = observation.strength
        item.signals = list(observation.signals)
        item.source_count = observation.source_count
        item.latest_at = observation.latest_at
        item.shape = observation.shape
        if binding:
            binding.shape = observation.shape
    if initial and overlap and not seen:
        raise AppError("project_duplicate", "该目录的项目已经在其他授权范围内。", 409)
    for identity, item in current.items():
        if identity not in seen:
            item.present = False
            item.source_changed = None
    root.issue = "project_overlap" if overlap else None
    root.checked_at = now
    root.attempted_at = now
    root.next_check = _next_check(root, now)
    if not initial:
        root.touch()
    db.flush()


def failure(db, root, code, now):
    root.issue = code if code in ISSUES else "scan_failed"
    if code == "project_root_changed":
        root.automatic = False
        root.daily_at = None
    root.attempted_at = now
    root.next_check = _next_check(root, now)
    root.touch()
    log(db, root.owner_id, "project_index", root.issue, root.id)


def schedule(db, root, automatic, now, *, daily_at=None):
    if automatic and root.issue == "project_root_changed":
        raise AppError("project_root_changed", ISSUES["project_root_changed"], 409)
    root.automatic = automatic
    root.daily_at = daily_at if automatic else None
    root.next_check = _next_check(root, now)
    root.touch()
    action = "daily" if root.daily_at else "resume" if automatic else "pause"
    log(db, root.owner_id, "project_index", action, root.id)


def revoke(db, root):
    # Foreign-key cascade removes the grant and its relative paths, not confirmed projects.
    log(db, root.owner_id, "project_index", "revoke", root.id)
    db.delete(root)
    db.flush()


def target(db, owner, key, data):
    root = owned(db, ProjectRoot, owner, key, data.version)
    item = owned(db, ProjectSighting, owner, data.entry_id)
    if item.root_id != root.id or not item.present:
        raise conflict()
    if db.scalar(select(ProjectBinding.id).filter_by(owner_id=owner, identity=item.identity)):
        raise AppError("project_duplicate", "已关联项目，请刷新。", 409)
    if item.ignored != (data.action == "restore"):
        raise conflict()
    if data.weak_confirmed != (item.strength == "weak" and data.action in ("add", "bind")):
        raise AppError("project_weak", "请先确认单个源文件属于独立项目。", 409)
    if data.action == "bind":
        owned(db, Project, owner, data.project_id, data.project_version)
    if data.action == "add" and bool(Matches(db, owner).possible(item)) != data.separate:
        raise AppError("project_duplicate", "疑似相同项目，请先刷新并核对绑定目标。", 409)
    return root, item


def _validate_observation(item, observation):
    if not observation or (
        observation.identity != item.identity
        or observation.strength != item.strength
        or observation.source_count != item.source_count
        or observation.latest_at != item.latest_at
        or observation.shape != item.shape
        or list(observation.signals) != item.signals
    ):
        raise conflict()
    _safe_name(item.name)


def review(db, owner, key, data, observation):
    root, item = target(db, owner, key, data)
    if data.action in ("restore", "ignore"):
        item.ignored = data.action == "ignore"
    else:
        _validate_observation(item, observation)
        if data.action == "add":
            projects.create(
                db,
                owner,
                ProjectCreate(confirm=True, name=item.name, follow=False),
                observation=observation,
                indexed=True,
            )
        else:
            projects.verify_folder(
                db, owner, data.project_id, data.project_version, observation, indexed=True
            )
    root.touch()
    log(db, owner, "project_index", data.action, item.id)
    db.flush()


def pending(db, owner):
    """Count persisted, unhandled sightings. Reading the badge never accesses disk locations."""
    bound = select(ProjectBinding.id).where(
        ProjectBinding.owner_id == owner, ProjectBinding.identity == ProjectSighting.identity
    )
    return spec.Pending(
        count=db.scalar(
            select(func.count(ProjectSighting.identity.distinct()))
            .join(ProjectRoot, ProjectSighting.root_id == ProjectRoot.id)
            .where(
                ProjectRoot.owner_id == owner,
                ProjectSighting.owner_id == owner,
                ProjectSighting.present.is_(True),
                ProjectSighting.ignored.is_(False),
                ~bound.exists(),
            )
        )
    )


def _parent_name(root, item):
    # A nested workspace may contain its own projects/ container. Only its
    # validated display label may leave the service, never a path or ancestor.
    parts = item.location.split("/")
    if len(parts) == 3 and parts[1].casefold() == "projects":
        return display_name(parts[0]) or "名称已隐藏"
    return root.name


def choices(db, owner):
    """Separate projection: older strict index clients still receive their original shape."""
    index = listing(db, owner)
    sightings = {row.id: row for row in all_for(db, ProjectSighting, owner)}
    present = [row for row in sightings.values() if row.present]
    names = Counter(normalized(row.name) for row in present)
    shapes = Counter(row.shape for row in present if row.shape)
    identities = Counter(row.identity for row in present)

    def block(root, entry, row, parent):
        if entry.state != "pending":
            return "handled"
        if root.issue or "名称已隐藏" in (parent, entry.name):
            return "unavailable"
        if root.overlap or identities[row.identity] > 1:
            return "overlap"
        if entry.strength == "weak":
            return "weak"
        if entry.possible_ids or names[normalized(row.name)] > 1 or shapes[row.shape] > 1:
            return "similar"
        return None

    def choice(root, entry):
        item = sightings[entry.id]
        parent = _parent_name(root, item)
        return spec.Choice(
            **entry.model_dump(), parent_name=parent, batch_block=block(root, entry, item, parent)
        )

    def grouped(root):
        rows = [choice(root, entry) for entry in root.entries]
        # Only group inside this grant. Same labels do not imply a shared folder.
        newest = defaultdict(int)
        for entry in rows:
            key = normalized(entry.name)
            newest[key] = max(newest[key], entry.latest_at or 0)

        def rank(entry):
            name = normalized(entry.name)
            return (
                -int(newest[name] // 1000),
                name,
                entry.latest_at is None,
                -((entry.latest_at or 0) // 1000),
                normalized(entry.parent_name),
                entry.id,
            )

        return sorted(rows, key=rank)

    return spec.Choices(
        roots=[
            spec.ChoiceRoot(
                **root.model_dump(exclude={"entries"}),
                entries=grouped(root),
            )
            for root in index.roots
        ]
    )


def batch_targets(db, owner, key, data):
    root = owned(db, ProjectRoot, owner, key, data.version)
    view = next(r for r in choices(db, owner).roots if r.id == root.id)
    allowed = {entry.id for entry in view.entries if entry.batch_block is None}
    if not allowed.issuperset(data.entry_ids):
        raise conflict()
    items = {
        row.id: row
        for row in all_for(
            db,
            ProjectSighting,
            owner,
            ProjectSighting.root_id == key,
            ProjectSighting.id.in_(data.entry_ids),
        )
    }
    if len(items) != len(data.entry_ids):
        raise conflict()
    return root, [items[item_id] for item_id in data.entry_ids]


def add_candidates(db, owner, key, data, observations, *, follow=False):
    root, items = batch_targets(db, owner, key, data)
    if len(items) != len(observations):
        raise conflict()
    for item, observation in zip(items, observations, strict=True):
        _validate_observation(item, observation)
    for item, observation in zip(items, observations, strict=True):
        projects.create(
            db,
            owner,
            ProjectCreate(confirm=True, name=item.name, follow=follow),
            observation=observation,
            indexed=True,
        )
        log(db, owner, "project_index", "follow" if follow else "add", item.id)
    root.touch()
    db.flush()
