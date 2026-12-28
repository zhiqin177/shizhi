"""Aggregate scoped project evidence and ask for human decisions, never accept on scan."""

import re
import threading
from datetime import datetime
from typing import get_args

from sqlalchemy import select

from app.core.errors import AppError, conflict
from app.models.library import Project, Proposal, now_ms
from app.models.workspace import WorkspaceLink
from app.repositories.owned import all_for, owned, writing
from app.schemas.library import Evidence, Progress, ProjectEdit, Review
from app.schemas.workspace import (
    Activity,
    ActivityReply,
    Board,
    Difference,
    Event,
    Facts,
    Problem,
    Reply,
    WorkspaceCard,
)
from app.services import projects
from app.services.research import SHANGHAI, digest
from app.tools.documents import ReadIssue, private_text
from app.tools.workspace import identity
from app.tools.workspace_example import EXAMPLE, sample_capture

FLOW = {
    "not_started": "待开工",
    "doing": "进行中",
    "checking": "自检通过，等待本人验收",
    "completed": "流程标记为完成",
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


def handoff_evidence(facts, field):
    return Evidence(
        kind="progress_file", label=STAMP + " · " + facts.origins[field], observed_at=facts.clock
    ).model_dump()


def refresh_proposals(db, row, project):
    facts = Facts.model_validate(row.facts)
    changed = False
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
    # A conflicting snapshot cannot retire prior decisions, even for fields
    # omitted from that snapshot. Compare again on a reliable refresh.
    if active(row, project) and not row.error and not facts.conflicts:
        dismissed = {
            k: v
            for k, v in row.dismissed.items()
            if k in suggested and proposal_mark(k, suggested[k]) == v
        }
        if dismissed != row.dismissed:
            row.dismissed = dismissed
            changed = True
    for pending in queue(db, row.owner_id, project):
        key = next(iter(pending.fields))
        if key in suggested and pending.fields[key] == suggested[key] and key not in row.dismissed:
            # Same wording can move between fields or be restated in a later
            # snapshot. Update only the pending handoff, never a past decision.
            proof = [handoff_evidence(facts, key), *pending.evidence[1:]]
            if pending.evidence != proof or pending.effective_at != max(
                e["observed_at"] for e in proof
            ):
                projects.set_support(pending, proof)
                changed = True
            suggested.pop(key)
        else:
            pending.state = "superseded"
            pending.touch()
            changed = True
    for field, proposed in suggested.items():
        if field in row.dismissed:
            continue
        changed = True
        fields = {field: proposed}
        db.add(
            Proposal(
                owner_id=row.owner_id,
                project_id=project.id,
                fields=fields,
                evidence=[handoff_evidence(facts, field)],
                effective_at=facts.clock,
                digest=digest(project.id, fields),
            )
        )
    db.flush()
    return changed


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
    previous = Facts.model_validate(row.facts)
    # A missing history is still stale. Only a matching impossible transition
    # can retire an older, unverified claim without a newer acceptance.
    disproved = (
        not previous.accepted_to
        and (previous.accepted, previous.accepted_on) in capture.facts._invalid_events
    )
    if scope.mode != "example" and (
        capture.facts.clock < previous.clock
        or (capture.facts.accepted_on < previous.accepted_on and not disproved)
    ):
        mark_error(db, owner, row, "stale")
        return row
    row.observed_at = when
    # Session counts are contextual, never approval inputs. A new worker on the same
    # project must not invalidate a pending choice if the source facts did not change.
    row.activity = activity
    updated = row.facts != snap or bool(row.error) or row.scenario != scenario
    if updated:
        row.facts, row.error, row.scenario = snap, "", scenario
    # Older builds could save current facts alongside yesterday's pending
    # evidence. Reconcile on authorized sync even when the snapshot matches.
    reconciled = (updated or active(row, project)) and refresh_proposals(db, row, project)
    if updated or reconciled:
        row.touch()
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
    facts = Facts.model_validate(row.facts)
    values = facts.progress.model_dump(mode="json", exclude_unset=True)
    pending = []
    for record in queue(db, owner, p):
        key, value = next(iter(record.fields.items()))
        if key not in facts.origins or key in facts.conflicts or values.get(key) != value:
            continue
        before = getattr(p, key)
        pending.append(
            Difference(
                id=record.id,
                field=key,
                before=before,
                proposed=value,
                evidence=(
                    "虚构演练 · " + facts.origins[key]
                    if row.mode == "example"
                    else handoff_evidence(facts, key)["label"]
                ),
                changed=before not in ("", None),
            )
        )
    pending.sort(key=lambda c: projects.FIELDS.index(c.field))
    events = []
    for e in projects.recent_events(db, owner, p.id, limit=32):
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
        facts=facts,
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
        if not row.dismissed or row.error or Facts.model_validate(row.facts).conflicts:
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
            # The trusted current-product producer is bound to the running code's
            # folder and its three handoff files. A session-only capture adds no proof.
            facts = capture.facts
            if not row and not (facts.phase or facts.origins or facts.last or facts.direction):
                raise ReadIssue("no_fields")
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


def sentence(text):
    """Punctuate display text only, leaving the saved value and its evidence intact."""
    return (
        text
        if text.endswith(("。", "！", "？", "…", ".", "!", "?"))
        else text.rstrip("，,、；;") + "。"
    )


def field_answer(card, field):
    """Report the decision first. A value in the source is not itself a proposal."""
    label = LABELS[field]
    saved = getattr(card.saved, field)
    value = getattr(card.facts.progress, field)
    origin = card.facts.origins.get(field, "项目状态")
    personal = "本人核对记录"
    record = sentence(f"上次采纳的{label}是{saved}" if saved else f"尚未采纳{label}")
    if card.facts.conflicts:
        return record + "阶段记录不一致，暂不采用来源中的变化。", [personal, "流程状态与项目状态"]
    if field in card.dismissed:
        notice = "已忽略来源中的新建议，原采纳记录不变。" if saved else "已忽略来源中的建议。"
        return record + notice, [personal]
    if not value:
        if saved:
            return record + f"这次来源未明确{label}。", [personal, "项目状态"]
        return {
            "risk": "来源未明确风险，当前没有待核对的风险建议。",
            "due": "没有明确截止日期。最近更新和验收日期都不作为期限。",
            "next_step": "目前没有可靠的下一步，暂不推断。",
        }[field], ["项目状态"]
    if saved == value:
        return record, [personal, "当前来源 · " + origin]
    pending = any(p.field == field and p.proposed == str(value) for p in card.pending)
    if pending and not card.error and card.status == "active":
        return record + sentence(f"待核对的{label}为{value}"), [personal, origin] if saved else [origin]
    if saved:
        return record, [personal]
    return sentence(f"来源中的{label}尚未采纳，记录为{value}"), [origin]


def activity_answer(activity):
    notices = set(activity.notices)
    parts = [
        detail
        for code, detail in (
            ("index_off", "本机未开启会话索引。"),
            ("no_index", "没有可核对的会话索引。"),
            ("unavailable", "当前无法核实会话索引。"),
            ("index_busy", "索引仍在更新，仅统计已落盘的记录。"),
            ("partial", "会话记录不完整，数量仅为已读部分。"),
        )
        if code in notices
    ]
    total = sum(c.sessions for c in activity.runners)
    if total:
        names = "、".join(f"{c.engine} {c.sessions} 个" for c in activity.runners)
        direct = sum(c.direct for c in activity.runners)
        parts.append(f"工作区会话去重后，已知 {names}。")
        if direct == total:
            parts.append(f"这 {direct} 个定位到当前产品。")
        elif direct:
            parts.append(f"其中 {direct} 个定位到当前产品，{total - direct} 个只定位到工作区。")
        else:
            parts.append("都只定位到工作区，无法归给具体项目。")
    elif not parts:
        parts.append("本次索引中未找到匹配的会话。")
    elif notices <= {"index_busy", "partial", "scope_only"}:
        parts.append("已读部分未找到匹配的会话。")
    basis = "工作区和产品标识" if activity.workspace_match else "当前产品标识和交接记录"
    return "".join(parts) + (
        f"以{basis}核对当前产品目录和交接文件。会话或任务请求本身不能证明项目存在。"
    )


def answer(card, text):
    f = card.facts
    source = f.progress
    approved = card.saved

    def say(msg, evidence):
        if card.error or card.status in {"paused", "hidden"}:
            msg = "以下是上次核对的快照。" + msg
            evidence = evidence.replace("当前来源 · ", "上次来源 · ")
            when = datetime.fromtimestamp(card.observed_at / 1000, SHANGHAI)
            evidence += f" · 上次核对 {when:%Y-%m-%d %H:%M}"
        return Reply(answer=msg, evidence=evidence)

    # A past decision can be the object of a question or of a new command.
    # Keep any actual action verb, including in polite requests.
    intent = re.sub(r"已(?:经)?(?:采纳|忽略)|(?:采纳|忽略)(?:了|过)|我采纳的", "", text)
    if re.search("确认跟进|暂停|撤销|帮我改|改成|改为|删除|接受|采纳|忽略|发给", intent):
        return say("这条消息没有修改记录。请在项目卡上核对后操作。", "本机只读问答")
    release = re.search("发布|上线|上架", text)
    gate = re.search("自检|验收|开工", text)
    requested = []
    if "风险" in text:
        requested.append("risk")
    if re.search("截止|到期|哪天|期限|什么时候交|deadline|DDL", text, re.I) or (
        "日期" in text and not (gate or release or "更新" in text)
    ):
        requested.append("due")
    if re.search("下一步|接下来|下一件|后面|接着|下一项|还要做|往下做", text):
        requested.append("next_step")
    if not (release or gate or requested) and re.search(
        "几个项目|重复|合并|识别|会话|Orca|Codex|Harness|执行器|发现|查不到|没检测|依据", text, re.I
    ):
        reply = say(activity_answer(card.activity), "工作区与产品标识")
        return ActivityReply(**reply.model_dump(), activity=card.activity, observed_at=card.observed_at)
    if re.search("采纳了|已(?:经)?采纳|采纳过|我采纳的|已确认的|我确认过|哪些.*采纳", text):
        values = [
            sentence(f"{LABELS[k]}为{getattr(approved, k)}")
            for k in requested or projects.FIELDS
            if getattr(approved, k)
        ]
        subject = "、".join(LABELS[k] for k in requested) or "进度"
        return say(
            "你已采纳的记录中，" + "".join(values) if values else f"你还没有采纳{subject}。",
            "本人核对记录",
        )
    if not requested and re.search("冲突|差异|待核对|不一致", text):
        if f.conflicts:
            return say("项目文档与流程记录的阶段不同，已保留之前的核对结果。", "流程状态与项目状态")
        if card.pending:
            return say(
                "还需核对"
                + "、".join(LABELS[d.field] for d in card.pending)
                + "。未采纳的变化不会覆盖当前记录。",
                "待核对变更",
            )
        return say("当前没有待核对的变更。", "待核对变更")
    direction = re.search("方向|做什么产品|什么项目|哪个项目|项目是什么|做的什么|定位是什么", text)
    progress = gate or re.search(
        "做[到完]|阶段|进度|通过|怎么样|完成|状态|哪一步|进展|做到哪|停在", text
    )
    parts = []
    if direction:
        parts.append(
            "「"
            + card.name
            + "」"
            + ("的方向是" + f.direction.rstrip("。") + "。" if f.direction else "的方向暂未明确。")
        )
    if progress or (
        not direction and not requested and not release and re.search("现在|最近|当前|在做", text)
    ):
        if f.accepted_to:
            last = f"最近明确验收的是{f.accepted}（{f.accepted_on}）。"
        elif f.accepted:
            last = f"旧记录提到{f.accepted}，验收去向待核对。"
        else:
            last = "暂无可确认的验收记录。"
        if f.conflicts:
            parts.append(
                f"{last}流程记录为{f.phase}，项目文档为{f.recorded_phase}。阶段不一致，暂不更新进度。"
            )
        elif f.phase == "完成":
            parts.append(f"{last}流程记录已到终点。")
        else:
            current = source.stage or f.phase or "阶段未确定"
            # A descriptive heading can itself claim a release or a passed gate.
            # Answer from the stage number and the separate workflow records.
            if re.search("验收|自检|上线|发布|上架|已通过|已完成", current):
                current = (f.phase or f.recorded_phase or "阶段未确定").replace("阶段", "阶段 ", 1)
            message = f"{last}当前为{current}，{FLOW[f.state]}。"
            if f.state == "completed" and f.accepted and f.accepted != f.phase:
                message += "该完成标记不能证明当前阶段通过验收。"
            parts.append(message)
    if release:
        parts.append("仅凭项目流程和验收记录不能确认上线。")
    evidence = []
    if parts:
        evidence.append("项目状态与流程历史" if progress or release or not direction else "项目状态")
    for field in requested:
        message, refs = field_answer(card, field)
        parts.append(message)
        evidence.extend(refs)
    if parts:
        return say("\n".join(parts), "、".join(dict.fromkeys(evidence)))
    return say(
        "现有项目依据不足以回答。可以问我阶段、验收、下一步、截止日期或识别依据。", "本机只读问答"
    )
