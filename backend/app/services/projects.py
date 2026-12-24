"""A source can propose fields. Only a versioned human action can change the calendar."""

import json
import re
from datetime import date, datetime

from pydantic import ValidationError
from sqlalchemy import func, select

from app.core.errors import AppError
from app.models.library import Project, ProjectEvent, ProjectLink, Proposal, Source, now_ms
from app.repositories.audit import log
from app.repositories.owned import all_for, owned
from app.schemas.library import (
    Change,
    Evidence,
    History,
    Progress,
    ProjectCard,
    ProjectDetail,
    ProjectList,
)
from app.services import preferences
from app.services.research import SHANGHAI, digest, normalized, timestamp
from app.services.sources import stop_runs
from app.tools.documents import ReadIssue, private_text, text_bytes

FIELDS = ("stage", "next_step", "due", "risk")
HORIZON = preferences.DEFAULT_DAYS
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
    "更新日期": "updated_at",
    "更新时间": "updated_at",
    "updated_at": "updated_at",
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
            rows = []
            # Orca project status files often contain historical snapshots below the current one.
            # Only a supplied file is read, and only explicitly named fields can become proposals.
            section = re.search(r"(?m)^##\s+(?:当前阶段|当前进度|项目进展|当前状态)[ \t]*\r?$", text)
            if section:
                header = re.split(r"(?m)^##\s+", text[: section.start()], maxsplit=1)[0]
                for _, value in re.findall(
                    r"(?mi)^\s*(?:[-*#]+\s+)?(?:\*\*)?(项目名称|项目|项目名|project|name)(?:\*\*)?\s*[:：]\s*([^\n]+)",
                    header,
                ):
                    if normalized(value.strip("* \t\r")) != normalized(expected_name):
                        raise ReadIssue("wrong_project")
                text = re.split(r"(?m)^#{1,2}\s+", text[section.end() :], maxsplit=1)[0]
            for line in text.splitlines():
                m = re.fullmatch(
                    r"\s*(?:[-*]\s+)?(?:\*\*)?([^：:*\n]{1,18}?)(?:\*\*)?\s*[:：]\s*(.*)", line
                )
                if m:
                    rows.append((m[1], m[2]))
            raw = pairs(rows)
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
        when = timestamp(clean.pop("updated_at")) if "updated_at" in clean else file_time
        if not when or when > now_ms() + 300000:
            raise ReadIssue("invalid_text")
        if "due" in clean and clean["due"] in ("未定", "待定", "暂无", "无", None):
            clean["due"] = None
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


def candidate_hint(db, owner, name, identity, thread):
    if re.search(r"(?i)workshop|agent.?workshop|idea.?to.?launch|工坊|开发容器", name):
        return
    key = digest("candidate", identity, thread, name)
    if db.scalar(select(Project.id).where(Project.owner_id == owner, Project.hint_key == key)):
        return
    project = Project(owner_id=owner, name=name, state="candidate", hint_key=key)
    db.add(project)
    db.flush()
    event(db, project, "candidate", None, [])


def create(db, owner, data):
    fields = data.model_dump(mode="json", exclude={"name", "confirm", "follow"}, exclude_unset=True)
    check_fields({"name": data.name, **fields})
    row = Project(owner_id=owner, name=data.name, state="active" if data.follow else "candidate")
    db.add(row)
    db.flush()
    sources = manual_evidence()
    change_fields(row, fields, sources)
    event(db, row, "follow" if data.follow else "candidate", None, sources)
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


def close_applied(db, row):
    # Keep unrelated pending fields, remove only fields already confirmed by the owner.
    for proposal in all_for(
        db, Proposal, row.owner_id, Proposal.project_id == row.id, Proposal.state == "pending"
    ):
        narrow(proposal, {k: v for k, v in proposal.fields.items() if getattr(row, k) != v})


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
        row.state = data.state
    if row.state == "candidate" and fields:
        raise AppError("not_followed", "候选项目不能更新日程，请先选择跟进。", 409)
    if row.state in {"paused", "completed"}:
        for source in all_for(db, Source, owner, Source.project_id == key, Source.enabled.is_(True)):
            stop_runs(db, source)
            source.enabled = False
            source.automatic = False
            source.next_collection_at = None
            source.touch()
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
    for older in pending:
        if older.digest == marker or not (older.fields.keys() & fields.keys()):
            continue
        relevant = [
            x for x in older.evidence if x["source_id"] == source.id and x["observed_at"] < when
        ]
        if not relevant:
            continue
        remaining = [x for x in older.evidence if x not in relevant]
        if remaining:
            # Another source independently supported the whole suggestion.
            older.evidence = remaining
            older.effective_at = max(e["observed_at"] for e in remaining)
            older.touch()
        else:
            narrow(older, {k: v for k, v in older.fields.items() if k not in fields})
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
    match = next((p for p in pending if p.digest == marker and p.state == "pending"), None)
    if match:
        if evidence not in match.evidence:
            rows = [
                v for v in match.evidence if not (v["source_id"] == source.id and v["label"] == label)
            ]
            match.evidence = sorted(
                [*rows, evidence], key=lambda e: (e["kind"] != "progress_file", -e["observed_at"])
            )[:32]
            match.effective_at = max(match.effective_at, when)
            match.touch()
        return "duplicates"
    decided = db.scalar(
        select(Proposal)
        .where(
            Proposal.owner_id == owner,
            Proposal.project_id == project.id,
            Proposal.digest == marker,
            Proposal.state.in_(("accepted", "edited", "ignored", "superseded")),
        )
        .order_by(Proposal.updated_at.desc())
        .limit(1)
    )
    if decided and when <= decided.effective_at:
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


def review(db, owner, key, data):
    proposal = owned(db, Proposal, owner, key, data.version)
    project = owned(db, Project, owner, proposal.project_id, data.project_version)
    if project.state != "active" or proposal.state != "pending":
        raise AppError("review_closed", "项目或变更状态已改变，请刷新。", 409)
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
            evidence = [*evidence, *manual_evidence()]
        change_fields(project, fields, evidence)
    proposal.state = {"accept": "accepted", "ignore": "ignored", "edit": "edited"}[data.action]
    proposal.touch()
    project.touch()
    event(db, project, proposal.state, previous, evidence, proposal)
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

    def counts(model, *where):
        return dict(
            db.execute(
                select(model.project_id, func.count())
                .where(model.owner_id == owner, *where)
                .group_by(model.project_id)
            ).all()
        )

    pending = counts(Proposal, Proposal.state == "pending")
    linked = counts(ProjectLink)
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


def detail(db, owner, key):
    project = owned(db, Project, owner, key)
    card = cards(db, owner, [project], datetime.now(SHANGHAI).date())[0]
    changes = db.scalars(
        select(Proposal)
        .where(Proposal.owner_id == owner, Proposal.project_id == key, Proposal.state == "pending")
        .order_by(Proposal.effective_at.desc(), Proposal.id)
    )
    events = db.scalars(
        select(ProjectEvent)
        .where(ProjectEvent.owner_id == owner, ProjectEvent.project_id == key)
        .order_by(ProjectEvent.created_at.desc(), ProjectEvent.id.desc())
        .limit(100)
    )
    return ProjectDetail(
        **card.model_dump(),
        changes=[
            Change.model_validate(v, from_attributes=True)
            for v in sorted(
                changes, key=lambda row: not any(x["kind"] == "progress_file" for x in row.evidence)
            )
        ],
        events=[History.model_validate(v, from_attributes=True) for v in events],
    )
