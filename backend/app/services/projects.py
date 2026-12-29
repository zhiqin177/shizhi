"""A source can propose fields. Only a versioned human action can change the calendar."""

import json
from datetime import date, datetime

from pydantic import ValidationError
from sqlalchemy import func, literal_column, select

from app.core.errors import AppError
from app.models.app_profiles import AppProfile
from app.models.library import Project, ProjectEvent, ProjectLink, Proposal, Source, now_ms
from app.models.project_index import ProjectBinding
from app.repositories.audit import log
from app.repositories.owned import all_for, owned
from app.schemas.library import (
    Change,
    Evidence,
    FolderCheck,
    History,
    Progress,
    ProjectCard,
    ProjectDetail,
    ProjectList,
)
from app.services import preferences, project_bindings
from app.services.research import SHANGHAI, digest, normalized
from app.services.sources import stop_runs
from app.tools.documents import ReadIssue, private_text, text_bytes
from app.tools.progress_text import UPDATE_KEYS, declared_time, progress_rows
from app.tools.project_folder import Observation

FIELDS = ("stage", "next_step", "due", "risk")
HORIZON = preferences.DEFAULT_DAYS
EVIDENCE_LIMIT = 32
KEYS = {
    "项目名称": "name",
    "项目": "name",
    "项目名": "name",
    "project": "name",
    "name": "name",
    "阶段": "stage",
    "当前阶段": "stage",
    "stage": "stage",
    "项目阶段": "stage",
    "下一步": "next_step",
    "下一步行动": "next_step",
    "next_step": "next_step",
    "截止日期": "due",
    "截止日": "due",
    "期限": "due",
    "deadline": "due",
    "due": "due",
    "风险": "risk",
    "risk": "risk",
    **dict.fromkeys(UPDATE_KEYS, "updated_at"),
}


def parse_progress(filename, data, expected_name, file_time):
    if len(data) > 64 * 1024:
        raise ReadIssue("too_large")
    text = text_bytes(data)
    if private_text(text):
        raise ReadIssue("sensitive")

    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ReadIssue("invalid_text")
            result[key] = value
        return result

    try:
        if filename.lower().endswith(".json"):
            raw = json.loads(text, object_pairs_hook=pairs)
            if not isinstance(raw, dict):
                raise ReadIssue("invalid_text")
        else:
            raw = pairs(progress_rows(text, expected_name))
        clean = {}
        for key, value in raw.items():
            field = KEYS.get(key.strip().casefold())
            if not field:
                continue
            if field in clean:
                raise ReadIssue("invalid_text")
            if isinstance(value, str):
                value = value.strip()
                if private_text(value) or "\n" in value or "\r" in value:
                    raise ReadIssue("invalid_text")
            clean[field] = value
        name = clean.pop("name", "")
        if name and (not isinstance(name, str) or normalized(name) != normalized(expected_name)):
            raise ReadIssue("wrong_project")
        if not name and filename and filename.startswith("模板"):
            raise ReadIssue("no_fields")
        when = (
            declared_time(clean.pop("updated_at"), allow_epoch=True)
            if "updated_at" in clean
            else file_time
        )
        if not when or when > now_ms() + 300000:
            raise ReadIssue("invalid_text")
        due = clean.get("due")
        if isinstance(due, str):
            marker = due.removesuffix("。")
            if marker in ("未定", "待定", "暂无", "无"):
                clean["due"] = None
            elif marker == "未知":
                # No date evidence. Only an explicit unset can propose clearing it.
                del clean["due"]
        clean = {k: v for k, v in clean.items() if (v or k == "due" and v is None)}
        if not clean or any(v in ("待补充", "示例", "...", "待填写") for v in clean.values()):
            raise ReadIssue("no_fields")
        fields = Progress.model_validate(clean).model_dump(mode="json", exclude_unset=True)
        return fields, when
    except (ValueError, TypeError, RecursionError, ValidationError):
        raise ReadIssue("invalid_text") from None


def snapshot(row):
    return {name: getattr(row, name) for name in ("name", "state", *FIELDS)}


def event(db, row, action, previous, evidence, proposal=None):
    db.add(
        ProjectEvent(
            owner_id=row.owner_id,
            project_id=row.id,
            action=action,
            previous=previous,
            current=snapshot(row),
            evidence=evidence,
            proposal_id=proposal.id if proposal else None,
        )
    )
    log(db, row.owner_id, "project", action, row.id)


def manual_evidence():
    return [Evidence(kind="manual", label="本人确认", observed_at=now_ms()).model_dump()]


def check_fields(fields):
    if any(
        isinstance(value, str) and (private_text(value) or "\n" in value or "\r" in value)
        for value in fields.values()
    ):
        raise AppError("unsafe_content", "请移除疑似凭据或换行。", 422)


def change_fields(row, fields, evidence):
    source_map = dict(row.provenance)
    for name, value in fields.items():
        if name in FIELDS:
            setattr(row, name, value)
            source_map[name] = evidence
    row.provenance = source_map


def inventory_candidates(db, source, folders):
    """Register scoped observations once, never follow, link or update a prior decision."""
    keys = {digest("project-inventory-v1", source.identity, normalized(name)): name for name in folders}
    existing = set(
        db.scalars(
            select(Project.hint_key).where(
                Project.owner_id == source.owner_id, Project.hint_key.in_(keys)
            )
        )
    )
    # An export can only suggest a name. Don't create another card for a known
    # name or link the imported records by it. Distinct local folders can still
    # be reviewed separately in the directory index.
    known = {
        normalized(name)
        for name in db.scalars(select(Project.name).where(Project.owner_id == source.owner_id))
    }
    for key, name in keys.items():
        if key in existing or normalized(name) in known:
            continue
        project = Project(owner_id=source.owner_id, name=name, state="candidate", hint_key=key)
        db.add(project)
        db.flush()
        evidence = Evidence(
            kind="progress_file",
            source_id=source.id,
            label="导出清单列出独立文件夹和非空源码文件，尚未核实本机文件或跟进状态。",
            observed_at=now_ms(),
        )
        event(db, project, "candidate", None, [evidence.model_dump()])


def folder_required(db):
    return db.info.get("project_folder_required", False)


def _observations(owner):
    # The event is owner- and project-scoped. Never infer local evidence from
    # labels, a reported file list, a past follow or the latest timeline page.
    return (
        select(ProjectEvent.project_id, func.max(ProjectEvent.created_at))
        .join(ProjectBinding, ProjectBinding.project_id == ProjectEvent.project_id)
        .where(
            ProjectBinding.owner_id == owner,
            ProjectEvent.owner_id == owner,
            ProjectEvent.action == "folder_verified",
        )
        .group_by(ProjectEvent.project_id)
    )


def require_folder(db, owner, key=None):
    if not folder_required(db):
        return
    if key and db.scalar(_observations(owner).where(ProjectEvent.project_id == key)):
        return
    raise AppError("project_unverified", "请先选择项目自己的文件夹并核验非空源文件。", 409)


def _record_folder(db, row, observation: Observation, *, indexed=False):
    project_bindings.bind(db, row, observation)
    label = (
        "本人确认了目录中的项目，已复核自有源文件元数据。未读取代码正文。"
        if indexed
        else "本人选择了项目文件夹，已核对非空源文件的元数据。未读取代码或保存路径。"
    )
    if observation.strength == "weak":
        label += "仅见独立脚本，是否跟进由本人决定。"
    evidence = Evidence(
        kind="manual",
        label=label,
        observed_at=observation.observed_at,
    )
    event(db, row, "folder_verified", snapshot(row), [evidence.model_dump()])


def verify_folder(db, owner, key, version, observation: Observation, *, indexed=False):
    row = owned(db, Project, owner, key, version)
    row.touch()
    _record_folder(db, row, observation, indexed=indexed)
    db.flush()


def create(db, owner, data, *, observation: Observation | None = None, indexed=False):
    if data.follow and observation and observation.strength == "weak":
        raise AppError("project_weak", "单个脚本需要先建立候选，核验后再单独确认跟进。", 409)
    if data.follow and observation is None:
        require_folder(db, owner)
    fields = data.model_dump(
        mode="json", exclude={"name", "confirm", "follow", "verify_folder"}, exclude_unset=True
    )
    check_fields({"name": data.name, **fields})
    row = Project(owner_id=owner, name=data.name, state="active" if data.follow else "candidate")
    db.add(row)
    db.flush()
    sources = manual_evidence()
    change_fields(row, fields, sources)
    event(db, row, "follow" if data.follow else "candidate", None, sources)
    if observation is not None:
        _record_folder(db, row, observation, indexed=indexed)
    db.flush()
    return detail(db, owner, row.id)


def narrow(proposal, fields):
    if fields == proposal.fields:
        return
    if not fields:
        proposal.state = "superseded"
    else:
        proposal.fields = fields
        proposal.digest = digest(proposal.project_id, fields)
    proposal.touch()


def combined_evidence(items):
    # One current observation per authorized location and file. A later drop
    # can be newer than the primary file without taking its display priority.
    latest = {}
    for item in items:
        key = item["source_id"], item["kind"], item["label"]
        if key not in latest or item["observed_at"] > latest[key]["observed_at"]:
            latest[key] = item
    ordered = sorted(
        latest.values(),
        key=lambda e: (
            e["kind"] != "progress_file",
            -e["observed_at"],
            e["label"],
            e["source_id"] or "",
        ),
    )
    if len(ordered) <= EVIDENCE_LIMIT:
        return ordered
    # Reserve one place per source before allowing multiple files from the
    # same drop folder. Preserve primary-first ordering in the final list.
    sources = set()
    first, extra = [], []
    for i, item in enumerate(ordered):
        (extra if item["source_id"] in sources else first).append(i)
        sources.add(item["source_id"])
    return [ordered[i] for i in sorted((first + extra)[:EVIDENCE_LIMIT])]


def set_support(proposal, evidence):
    proposal.evidence = evidence
    proposal.effective_at = max(e["observed_at"] for e in evidence)
    if proposal.id is not None:
        proposal.touch()


def consolidate(pending):
    # Different proposals can become identical when only some fields survive.
    # Invalidate both old versions, including the surviving row's old form.
    by_digest = {}
    for item in pending:
        if item.state != "pending":
            continue
        first = by_digest.setdefault(item.digest, item)
        if first is not item:
            set_support(first, combined_evidence([*first.evidence, *item.evidence]))
            narrow(item, {})
    return by_digest


def pending_change(group):
    """Present identical legacy rows together without modifying any of them."""
    first = min(group, key=lambda row: row.id)
    change = Change.model_validate(first, from_attributes=True)
    if len(group) > 1:
        rows = combined_evidence(e for proposal in group for e in proposal.evidence)
        change.evidence = [Evidence.model_validate(e) for e in rows]
        change.effective_at = max(e["observed_at"] for e in rows)
        # Bind the read-only view to every contributing row. This is a safe
        # integer in JS, distinct from the ordinary small per-row versions.
        members = sorted((row.id, row.version) for row in group)
        change.version = (1 << 52) + int(digest(first.digest, members, rows)[:13], 16)
    return change


def pending_views(db, owner, project_id):
    """Use the same field-level conflict set for preview and transactional review."""
    groups = {}
    for row in all_for(
        db, Proposal, owner, Proposal.project_id == project_id, Proposal.state == "pending"
    ):
        groups.setdefault((row.digest, tuple(sorted(row.fields.items()))), []).append(row)

    views = {}
    by_field = {}
    for group in groups.values():
        group.sort(key=lambda row: row.id)  # Consolidate into the displayed legacy representative.
        change = pending_change(group)
        views[change.id] = change, group
        for field, value in change.fields.items():
            by_field.setdefault(field, []).append((change.id, change.version, value))

    # A different source may introduce a competing value without touching either the
    # original suggestion or the project. Include the versions of all opinions on that
    # field, so a change of supporting evidence also requires a fresh review.
    conflicts = {
        field: digest(field, sorted(items))
        for field, items in by_field.items()
        if len({value for _, _, value in items}) > 1
    }
    for change, _ in views.values():
        scope = {k: conflicts[k] for k in change.fields if k in conflicts}
        if scope:
            key = digest("progress-conflict-v1", change.id, change.version, scope)
            change.version = (1 << 52) + int(key[:13], 16)
    return views


def close_applied(db, row):
    # Keep unrelated pending fields, remove only fields already confirmed by the owner.
    pending = list(
        all_for(db, Proposal, row.owner_id, Proposal.project_id == row.id, Proposal.state == "pending")
    )
    # Only a narrowed field set can create a new match. Updating project
    # state must leave unrelated legacy rows and their cutoff times intact.
    affected = set()
    for proposal in pending:
        remaining = {k: v for k, v in proposal.fields.items() if getattr(row, k) != v}
        if remaining != proposal.fields:
            narrow(proposal, remaining)
            if remaining:
                affected.add(proposal.digest)
    if affected:
        consolidate(p for p in pending if p.digest in affected)


def stop_if_inactive(db, row):
    if row.state in {"paused", "completed"}:
        # A read grant may exist even when its collection switch was never turned on.
        grants = select(Source.id).filter_by(owner_id=row.owner_id, project_id=row.id)
        for profile in all_for(db, AppProfile, row.owner_id, AppProfile.source_id.in_(grants)):
            profile.source_id = None
            profile.touch()
            log(db, row.owner_id, "app_profile", "read_revoke", profile.id)
        for source in all_for(
            db, Source, row.owner_id, Source.project_id == row.id, Source.enabled.is_(True)
        ):
            stop_runs(db, source)
            source.enabled = False
            source.automatic = False
            source.next_collection_at = None
            source.touch()


def edit(db, owner, key, data):
    row = owned(db, Project, owner, key, data.version)
    previous = snapshot(row)
    fields = data.progress.model_dump(mode="json", exclude_unset=True) if data.progress else {}
    check_fields({"name": data.name, **fields})
    if data.name:
        row.name = data.name
    if data.state:
        if row.state == "candidate" and data.state != "active":
            raise AppError("not_followed", "请先选择跟进项目。", 409)
        if data.state == "active" or (row.state == "paused" and data.state == "completed"):
            require_folder(db, owner, key)
        row.state = data.state
    if row.state == "candidate" and fields:
        raise AppError("not_followed", "候选项目不能更新日程，请先选择跟进。", 409)
    stop_if_inactive(db, row)
    evidence = manual_evidence()
    change_fields(row, fields, evidence)
    if snapshot(row) == previous:
        raise AppError("no_change", "项目内容没有变化。", 422)
    row.touch()
    action = row.state if row.state != previous["state"] else "edit"
    event(db, row, action, previous, evidence)
    close_applied(db, row)
    db.flush()
    return detail(db, owner, key)


def receive(db, owner, source, fields, when, label):
    project = owned(db, Project, owner, source.project_id)
    if project.state != "active":
        raise ReadIssue("paused")
    # Drop folders may deliver a new deadline before an older, unrelated risk note.
    # Keep one freshness watermark per field so one cannot discard the other.
    stamps = dict(source.checkpoint.get("progress_times", {}))
    fields = {key: value for key, value in fields.items() if when >= stamps.get(key, 0)}
    if not fields:
        return "ignored"
    for key in fields:
        stamps[key] = when
    source.checkpoint = {**source.checkpoint, "progress_times": stamps}
    changed = {k: v for k, v in fields.items() if getattr(project, k) != v}
    evidence = Evidence(
        source_id=source.id, kind=source.kind, label=label, observed_at=when
    ).model_dump()
    marker = digest(project.id, changed)
    pending = list(
        all_for(db, Proposal, owner, Proposal.project_id == project.id, Proposal.state == "pending")
    )
    # A new snapshot from the same origin cancels only the older fields it actually supersedes.
    split = []
    affected = {marker}
    for older in pending:
        if older.digest == marker or not (older.fields.keys() & fields.keys()):
            continue
        relevant = [
            x for x in older.evidence if x["source_id"] == source.id and x["observed_at"] < when
        ]
        if not relevant:
            continue
        remaining = [x for x in older.evidence if x not in relevant]
        untouched = {k: v for k, v in older.fields.items() if k not in fields}
        if remaining and untouched:
            # Each proposal has one evidence list shared by every field. Keep
            # all support for the untouched fields, and only independent
            # support for the previous values of the fields being replaced.
            overlap = {k: v for k, v in older.fields.items() if k in fields}
            key = digest(project.id, overlap)
            split.append((key, overlap, remaining))
            affected.add(key)
        if remaining and not untouched:
            set_support(older, remaining)
        else:
            narrow(older, untouched)
            if untouched:
                affected.add(older.digest)
    # Other groups remain a read-only projection, including their old timestamps.
    groups = consolidate(p for p in pending if p.digest in affected)
    for key, subset, rows in split:
        if key in groups:
            other = groups[key]
            set_support(other, combined_evidence([*other.evidence, *rows]))
        else:
            other = Proposal(
                owner_id=owner,
                project_id=project.id,
                fields=subset,
                digest=key,
                evidence=rows,
                effective_at=max(e["observed_at"] for e in rows),
            )
            db.add(other)
            groups[key] = other
    if not changed:
        previous = dict(project.provenance)
        for key in fields:
            current = previous.get(key, [])
            if not any(x["source_id"] == source.id and x["label"] == label for x in current):
                previous[key] = [*current, evidence][-20:]
        if previous != project.provenance:
            project.provenance = previous
            project.touch()
            event(db, project, "corroborated", snapshot(project), [evidence])
        return "duplicates"
    match = groups.get(marker)
    if match:
        rows = combined_evidence([*match.evidence, evidence])
        if rows != match.evidence:
            set_support(match, rows)
        return "duplicates"
    # A superseded suggestion is not a decision by the owner. It can only
    # block a replay of the same source, never a different source's late field.
    decided = db.scalars(
        select(Proposal)
        .where(
            Proposal.owner_id == owner,
            Proposal.project_id == project.id,
            Proposal.digest == marker,
            Proposal.effective_at >= when,
            Proposal.state.in_(("accepted", "edited", "ignored", "superseded")),
        )
        .execution_options(yield_per=32)
    )
    for prior in decided:
        if prior.state != "superseded" or any(
            e["source_id"] == source.id and e["observed_at"] >= when for e in prior.evidence
        ):
            return "ignored"
    db.add(
        Proposal(
            owner_id=owner,
            project_id=project.id,
            fields=changed,
            evidence=[evidence],
            effective_at=when,
            digest=marker,
        )
    )
    log(db, owner, "progress", "pending", project.id)
    db.flush()
    return "added"


def in_scope(field, scope):
    return (field == "due") == (scope == "due")


def split_suggestion(db, proposal, scope, data):
    """Resolve just this decision and keep unselected fields pending with their proof."""
    selected = {k: v for k, v in proposal.fields.items() if in_scope(k, scope)}
    if data.action == "edit":
        selected = {k: v for k, v in selected.items() if k in data.progress.model_fields_set}
        if selected.keys() != data.progress.model_fields_set:
            raise AppError("stale_version", "请核对建议中的字段后再修改。", 409)
    if not selected:
        raise AppError("stale_version", "建议不包含这类内容，请重新核对。", 409)
    if selected == proposal.fields:
        return proposal
    narrow(proposal, {k: v for k, v in proposal.fields.items() if k not in selected})
    decision = Proposal(
        owner_id=proposal.owner_id,
        project_id=proposal.project_id,
        fields=selected,
        digest=digest(proposal.project_id, selected),
        evidence=proposal.evidence,
        effective_at=proposal.effective_at,
    )
    db.add(decision)
    db.flush()
    return decision


def review(db, owner, key, data, *, scope=None):
    proposal = owned(db, Proposal, owner, key)
    project = owned(db, Project, owner, proposal.project_id, data.project_version)
    if proposal.state != "pending" and proposal.version == data.version:
        raise AppError("review_closed", "项目或变更状态已改变，请刷新。", 409)
    view = pending_views(db, owner, project.id).get(key)
    if not view or view[0].version != data.version:
        raise AppError("stale_version", "进度建议或依据有变化，请在项目详情重新核对。", 409)
    if project.state != "active" and not (scope and project.state == "completed"):
        raise AppError("review_closed", "项目或变更状态已改变，请刷新。", 409)
    _, group = view
    if len(group) > 1:
        # Only a review of the combined view can close its duplicate rows.
        consolidate(group)
    if scope:
        proposal = split_suggestion(db, proposal, scope, data)
    previous = snapshot(project)
    evidence = proposal.evidence
    if data.action != "ignore":
        fields = (
            proposal.fields
            if data.action == "accept"
            else data.progress.model_dump(mode="json", exclude_unset=True)
        )
        check_fields(fields)
        if data.action == "edit":
            manual = manual_evidence()
            # The legacy editor can add fields absent from the source.
            extra = {k: v for k, v in fields.items() if k not in proposal.fields}
            if extra:
                change_fields(project, extra, manual)
                fields = {k: v for k, v in fields.items() if k in proposal.fields}
            evidence = [*evidence, *manual]
        change_fields(project, fields, evidence)
    proposal.state = {"accept": "accepted", "ignore": "ignored", "edit": "edited"}[data.action]
    proposal.touch()
    project.touch()
    action = f"{scope}_{proposal.state}" if scope else proposal.state
    event(db, project, action, previous, evidence, proposal)
    db.flush()
    close_applied(db, project)
    db.flush()
    return detail(db, owner, project.id)


def bucket(state, due, today, horizon=HORIZON):
    if state != "active":
        return None
    if not due:
        return "undated"
    days = (date.fromisoformat(due) - today).days
    if days < 0:
        return "overdue"
    if days == 0:
        return "today"
    return "upcoming" if days <= horizon else "later"


def cards(db, owner, rows, today, horizon=None):
    if horizon is None:
        horizon = preferences.horizon(preferences.current(db, owner))

    def counts(model, count, *where):
        return dict(
            db.execute(
                select(model.project_id, count)
                .where(model.owner_id == owner, *where)
                .group_by(model.project_id)
            ).all()
        )

    pending = counts(Proposal, func.count(Proposal.digest.distinct()), Proposal.state == "pending")
    linked = counts(ProjectLink, func.count())
    strict = folder_required(db)
    verified = dict(db.execute(_observations(owner)).all()) if strict else {}

    def folder_check(row):
        if not strict:
            return None
        checked = verified.get(row.id)
        state = "verified" if checked else "candidate" if row.state == "candidate" else "legacy"
        return FolderCheck(state=state, verified_at=checked)

    return [
        ProjectCard(
            **snapshot(r),
            id=r.id,
            version=r.version,
            created_at=r.created_at,
            updated_at=r.updated_at,
            bucket=bucket(r.state, r.due, today, horizon),
            pending=pending.get(r.id, 0),
            linked=linked.get(r.id, 0),
            provenance=r.provenance,
            folder_check=folder_check(r),
        )
        for r in rows
    ]


def listing(db, owner, *, at=None):
    today = (
        datetime.now(SHANGHAI) if at is None else datetime.fromtimestamp(at / 1000, SHANGHAI)
    ).date()
    horizon = preferences.horizon(preferences.current(db, owner))
    projects = cards(db, owner, all_for(db, Project, owner), today, horizon)
    projects.sort(
        key=lambda r: (
            {"active": 0, "candidate": 1, "paused": 2, "completed": 3}[r.state],
            r.due or date.max,
            -r.updated_at,
            r.id,
        )
    )
    return ProjectList(today=today, horizon_days=horizon, projects=projects)


def recent_events(db, owner, key, *, limit):
    # Local SQLite serializes writes. Break millisecond ties by insertion order, not UUID.
    return db.scalars(
        select(ProjectEvent)
        .where(ProjectEvent.owner_id == owner, ProjectEvent.project_id == key)
        .order_by(ProjectEvent.created_at.desc(), literal_column("project_events.rowid").desc())
        .limit(limit)
    )


def detail(db, owner, key):
    project = owned(db, Project, owner, key)
    card = cards(db, owner, [project], datetime.now(SHANGHAI).date())[0]
    changes = [change for change, _ in pending_views(db, owner, key).values()]
    events = recent_events(db, owner, key, limit=100)
    return ProjectDetail(
        **card.model_dump(),
        changes=sorted(
            changes,
            key=lambda c: (
                not any(e.kind == "progress_file" for e in c.evidence),
                -c.effective_at,
                c.id,
            ),
        ),
        events=[History.model_validate(v, from_attributes=True) for v in events],
    )
