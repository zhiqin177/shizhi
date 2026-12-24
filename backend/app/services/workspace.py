"""Aggregate scoped project evidence and ask for human decisions, never accept on scan."""

import re
import threading
from typing import get_args

from sqlalchemy import select

from app.core.errors import AppError, conflict
from app.models.library import Project, ProjectEvent, Proposal, now_ms
from app.models.workspace import WorkspaceLink
from app.repositories.owned import all_for, owned, writing
from app.schemas.library import Evidence, Progress, ProjectEdit, Review
from app.schemas.workspace import (
    Activity,
    Board,
    Difference,
    Event,
    Facts,
    Problem,
    Reply,
    WorkspaceCard,
)
from app.services import projects
from app.services.research import digest
from app.tools.documents import ReadIssue, private_text
from app.tools.workspace import identity
from app.tools.workspace_example import EXAMPLE, sample_capture

FLOW = {
    "doing": "进行中",
    "checking": "自检通过，等待本人验收",
    "accepted": "已验收",
    "failed": "自检未通过",
    "unknown": "待核对",
}
LABELS = {"stage": "当前阶段", "next_step": "下一步", "due": "截止日期", "risk": "风险"}
PERSONAL = ("paused", "completed")
STAMP = "本机项目交接"


def linked(db, owner, scope):
    return db.scalar(
        select(WorkspaceLink).where(
            WorkspaceLink.owner_id == owner, WorkspaceLink.identity == identity(scope)
        )
    )


def key_for_capture(c):
    return c.facts.model_dump(mode="json", exclude_unset=True)


def active(row, project):
    return not row.hidden and project.state == "active"


def queue(db, owner, project):
    return [
        p
        for p in all_for(
            db, Proposal, owner, Proposal.project_id == project.id, Proposal.state == "pending"
        )
        if p.evidence and p.evidence[0].get("label", "").startswith(STAMP + " · ")
    ]


def proposal_mark(field, value):
    return digest("project-preview", field, value)


def refresh_proposals(db, row, project):
    facts = Facts.model_validate(row.facts)
    wanted = facts.progress.model_dump(mode="json", exclude_unset=True)
    if not active(row, project) or row.error:
        wanted = {}
    suggested = {
        k: v
        for k, v in wanted.items()
        if k in facts.origins
        and k not in facts.conflicts
        and v is not None
        and v != ""
        and getattr(project, k) != v
    }
    # Ignoring stays in effect while that field's suggestion is unchanged.
    if active(row, project) and not row.error:
        row.dismissed = {
            k: v
            for k, v in row.dismissed.items()
            if k in facts.conflicts or (k in suggested and proposal_mark(k, suggested[k]) == v)
        }
    for pending in queue(db, row.owner_id, project):
        key = next(iter(pending.fields))
        if key in suggested and pending.fields[key] == suggested[key] and key not in row.dismissed:
            suggested.pop(key)
        else:
            pending.state = "superseded"
            pending.touch()
    for field, proposed in suggested.items():
        if field in row.dismissed:
            continue
        evidence = Evidence(
            kind="progress_file", label=STAMP + " · " + facts.origins[field], observed_at=facts.clock
        )
        fields = {field: proposed}
        db.add(
            Proposal(
                owner_id=row.owner_id,
                project_id=project.id,
                fields=fields,
                evidence=[evidence.model_dump()],
                effective_at=facts.clock,
                digest=digest(project.id, fields),
            )
        )
    db.flush()


def ingest(db, owner, capture, scenario="start"):
    scope = capture.scope
    row = linked(db, owner, scope)
    snap = key_for_capture(capture)
    activity = capture.activity.model_dump()
    when = now_ms()
    if not row:
        marker = identity(scope)
        project = Project(owner_id=owner, name=scope.name, state="candidate", hint_key=marker)
        db.add(project)
        db.flush()
        projects.event(db, project, "candidate", None, [])
        row = WorkspaceLink(
            owner_id=owner,
            project_id=project.id,
            identity=marker,
            mode=scope.mode,
            scenario=scenario,
            facts=snap,
            activity=activity,
            observed_at=when,
        )
        db.add(row)
        db.flush()
        return row
    project = owned(db, Project, owner, row.project_id)
    if row.hidden or project.state in PERSONAL:
        return row
    if scope.mode != "example" and (
        capture.facts.clock < row.facts["clock"]
        or capture.facts.accepted_on < row.facts.get("accepted_on", "")
    ):
        mark_error(db, owner, row, "stale")
        return row
    row.observed_at = when
    # Session counts are contextual, never approval inputs. A new worker on the same
    # project must not invalidate a pending choice if the source facts did not change.
    row.activity = activity
    if row.facts != snap or row.error or row.scenario != scenario:
        row.facts, row.error, row.scenario = snap, "", scenario
        row.touch()
        refresh_proposals(db, row, project)
    return row


def mark_error(db, owner, row, code):
    if row is None or row.error == code:
        return
    row.error = code
    row.touch()
    refresh_proposals(db, row, owned(db, Project, owner, row.project_id))


def progress_from(data):
    return Progress.model_validate({k: v for k, v in (data or {}).items() if k in projects.FIELDS})


def presentation(db, owner, row):
    p = owned(db, Project, owner, row.project_id)
    pending = []
    for record in queue(db, owner, p):
        key, value = next(iter(record.fields.items()))
        before = getattr(p, key)
        pending.append(
            Difference(
                id=record.id,
                field=key,
                before=before,
                proposed=value,
                evidence=record.evidence[0]["label"],
                changed=before not in ("", None),
            )
        )
    pending.sort(key=lambda c: projects.FIELDS.index(c.field))
    events = []
    items = db.scalars(
        select(ProjectEvent)
        .where(ProjectEvent.owner_id == owner, ProjectEvent.project_id == p.id)
        .order_by(ProjectEvent.created_at.desc(), ProjectEvent.id.desc())
        .limit(32)
    )
    for e in items:
        before, after = progress_from(e.previous), progress_from(e.current)
        fields = [k for k in projects.FIELDS if getattr(before, k) != getattr(after, k)]
        if e.proposal_id and not fields:
            item = owned(db, Proposal, owner, e.proposal_id)
            fields = list(item.fields)
        events.append(
            Event(time=e.created_at, action=e.action, fields=fields, before=before, after=after)
        )
    return WorkspaceCard(
        id=row.id,
        version=row.version,
        mode=row.mode,
        name=p.name,
        status="hidden" if row.hidden else p.state,
        observed_at=row.observed_at,
        error=row.error or None,
        facts=Facts.model_validate(row.facts),
        activity=Activity.model_validate(row.activity),
        saved=progress_from(projects.snapshot(p)),
        pending=pending,
        dismissed=list(row.dismissed),
        history=events,
    )


def report(db, owner, scope, warning=None):
    row = linked(db, owner, scope)
    return Board(
        mode=scope.mode,
        warning=warning,
        cards=[presentation(db, owner, row)] if row else [],
        scenario=row.scenario if row else "start",
    )


def decide(db, owner, body):
    row = owned(db, WorkspaceLink, owner, body.id, body.version)
    p = owned(db, Project, owner, row.project_id)
    old = projects.snapshot(p)
    status = "hidden" if row.hidden else p.state
    legal = {
        "candidate": {"hide", "follow"},
        "hidden": {"restore"},
        "active": {"pause", "reopen"},
        "paused": {"resume"},
    }
    if body.action not in legal.get(status, set()):
        raise conflict()
    if body.action == "follow" and row.error:
        raise conflict()
    if body.action in ("hide", "restore"):
        row.hidden = body.action == "hide"
        projects.event(db, p, body.action, old, projects.manual_evidence())
    elif body.action == "reopen":
        if not row.dismissed or row.error:
            raise conflict()
        row.dismissed = {}
        projects.event(db, p, "reopen", old, projects.manual_evidence())
    else:
        target = "paused" if body.action == "pause" else "active"
        projects.edit(db, owner, p.id, ProjectEdit(state=target, version=p.version, confirm=True))
    row.touch()
    refresh_proposals(db, row, p)
    return row.mode


def review(db, owner, body):
    row = owned(db, WorkspaceLink, owner, body.id, body.version)
    p = owned(db, Project, owner, row.project_id)
    if row.error or not active(row, p):
        raise conflict()
    pool = {item.id: item for item in queue(db, owner, p)}
    if not set(body.changes) <= pool.keys():
        raise conflict()
    dismissed = dict(row.dismissed)
    for key in body.changes:
        item = pool[key]
        if body.action == "ignore":
            field, value = next(iter(item.fields.items()))
            dismissed[field] = proposal_mark(field, value)
        projects.review(
            db,
            owner,
            key,
            Review(version=item.version, project_version=p.version, action=body.action, confirm=True),
        )
    row.dismissed = dismissed
    row.touch()
    refresh_proposals(db, row, p)
    return row.mode


class Register:
    def __init__(self, db, source):
        self.db, self.source = db, source
        self._lock = threading.Lock()

    def scope(self, mode):
        return self.source.scope if mode == "current" else EXAMPLE

    def state(self, owner, mode):
        with self.db() as db:
            return report(db, owner, self.scope(mode))

    def _sync(self, owner, mode):
        scope = self.scope(mode)
        with self.db() as session:
            row = linked(session, owner, scope)
            if row and (row.hidden or owned(session, Project, owner, row.project_id).state in PERSONAL):
                return None
            scenario = row.scenario if row else "start"
        try:
            capture = self.source() if mode == "current" else sample_capture(scenario)
            if scope != capture.scope:
                raise ReadIssue("wrong_project")
        except (ReadIssue, OSError) as exc:
            code = getattr(exc, "code", "unavailable")
            warning = code if code in get_args(Problem) else "unavailable"
            with writing(self.db) as db:
                mark_error(db, owner, linked(db, owner, scope), warning)
            return warning
        with writing(self.db) as db:
            row = ingest(db, owner, capture, scenario)
            return row.error or None

    def refresh(self, owner, mode):
        with self._lock:
            warning = self._sync(owner, mode)
            with self.db() as db:
                return report(db, owner, self.scope(mode), warning)

    def scenario(self, owner, body):
        with self._lock, writing(self.db) as db:
            row = linked(db, owner, EXAMPLE)
            if (row.version if row else 0) != body.version:
                raise conflict()
            if row and (row.hidden or owned(db, Project, owner, row.project_id).state in PERSONAL):
                raise AppError("paused", "恢复候选或跟进后再切换示例。", 409)
            ingest(db, owner, sample_capture(body.example), body.example)
            db.flush()
            return report(db, owner, EXAMPLE)

    def action(self, owner, body, *, reviewing=False):
        with self._lock:
            with self.db() as db:
                row = owned(db, WorkspaceLink, owner, body.id, body.version)
                mode = row.mode
                expected = self.scope(mode)
                if row.identity != identity(expected):
                    raise conflict()
            if body.action in {"accept", "ignore", "follow", "reopen"}:
                # Recheck before consuming a preview. A different snapshot invalidates its version.
                if self._sync(owner, mode):
                    raise conflict()
            with writing(self.db) as db:
                (review if reviewing else decide)(db, owner, body)
            if body.action in {"restore", "resume"}:
                self._sync(owner, mode)
            return self.state(owner, mode)

    def ask(self, owner, body):
        if private_text(body.question):
            raise AppError("unsafe_text", "请勿输入敏感信息。", 422)
        with self.db() as db:
            row = owned(db, WorkspaceLink, owner, body.id, body.version)
            if row.identity != identity(self.scope(row.mode)):
                raise conflict()
            card = presentation(db, owner, row)
        return answer(card, body.question)


def answer(card, text):
    f = card.facts
    source = f.progress
    approved = card.saved

    def say(msg, evidence):
        if card.error or card.status in {"paused", "hidden"}:
            msg = "以下是上次核对的快照。" + msg
        return Reply(answer=msg, evidence=evidence)

    if re.search("确认跟进|暂停|撤销|帮我改|改成|删除|接受|采纳|忽略|发给", text) and not re.search(
        "哪些|为什么|是否|怎么|了吗", text
    ):
        return say("这条消息没有修改记录。请在项目卡上核对后操作。", "本机只读问答")
    if re.search(
        "几个项目|重复|合并|识别|会话|Orca|Codex|Harness|执行器|发现|依据|查不到|没检测", text, re.I
    ):
        engines = card.activity.runners
        names = "、".join(f"{c.engine} {c.sessions} 个" for c in engines)
        location = "工作区的去重会话为" + names + "。" if engines else "没有可核对的会话统计。"
        indirect = sum(c.sessions - c.direct for c in engines)
        if indirect:
            location += f"其中 {indirect} 个只定位到工作区，不能归给某一个项目。"
        return say(location + "以工作区和产品标识识别项目，进度另看项目文件。", "工作区与产品标识")
    if re.search("采纳了|已采纳|已确认的|我确认过|哪些.*采纳", text):
        values = [
            f"{LABELS[k]}为{getattr(approved, k)}" for k in projects.FIELDS if getattr(approved, k)
        ]
        return say(
            "你已采纳的记录中，" + "，".join(values) + "。" if values else "你还没有采纳进度。",
            "本人核对记录",
        )
    if re.search("风险|冲突|差异|待核对|不一致", text):
        if f.conflicts:
            return say("项目文档与流程记录的阶段不同，已保留之前的核对结果。", "流程状态与项目状态")
        if card.pending:
            return say(
                "还需核对"
                + "、".join(LABELS[d.field] for d in card.pending)
                + "。未采纳的变化不会覆盖当前记录。",
                "待核对变更",
            )
        return say(source.risk or "当前没有待核对的变更。", "本机交接")
    if re.search("截止|到期|哪天|期限|什么时候交|deadline|DDL", text, re.I):
        if not source.due and not approved.due:
            return say("没有明确截止日期。最近更新和验收日期都不作为期限。", "项目状态 · 截止日期")
        msg = f"已采纳的截止日期为 {approved.due}。" if approved.due else "还没有采纳截止日期。"
        if source.due and source.due != approved.due:
            msg += f"来源写的是 {source.due}，仍需本人核对。"
        return say(msg, "项目状态 · 截止日期")
    direction = re.search("方向|做什么产品|什么项目|哪个项目|项目是什么|做的什么|定位是什么", text)
    progress = re.search(
        "做[到完]|阶段|进度|验收|通过|怎么样|完成|状态|哪一步|发布|自检|进展|做到哪|停在", text
    )
    following = re.search("下一步|接下来|下一件|后面|接着|下一项|还要做|往下做", text)
    parts = []
    if direction:
        parts.append(
            "「"
            + card.name
            + "」"
            + ("的方向是" + f.direction.rstrip("。") + "。" if f.direction else "的方向暂未明确。")
        )
    if progress or (not direction and not following and re.search("现在|最近|当前|在做", text)):
        last = "最近明确验收的是" + f.accepted + "。" if f.accepted else "没有查到已验收记录。"
        if f.conflicts:
            parts.append(
                f"{last}流程记录为{f.phase}，项目文档为{f.recorded_phase}。阶段不一致，暂不更新进度。"
            )
        else:
            current = source.stage or f.phase or "阶段未确定"
            parts.append(f"{last}当前为{current}，{FLOW[f.state]}。")
    if following:
        planned = source.next_step
        if not planned:
            parts.append("目前没有可靠的下一步，暂不推断。")
        else:
            msg = (
                "已采纳的下一步是" if planned == approved.next_step else "文档里的下一步是"
            ) + planned
            if approved.next_step and planned != approved.next_step:
                msg += " 上次采纳的是" + approved.next_step
            parts.append(msg)
    if parts:
        return say(
            "\n".join(parts),
            "项目状态与流程历史" if progress or (not direction and not following) else "项目状态",
        )
    return say(
        "现有项目依据不足以回答。可以问我阶段、验收、下一步、截止日期或识别依据。", "本机只读问答"
    )
