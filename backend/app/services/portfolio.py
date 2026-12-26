"""A local Orca inventory and a separate set of user choices. Never follows or imports content."""

import re
import threading
from datetime import datetime
from typing import NamedTuple
from zoneinfo import ZoneInfo

from app.core.errors import AppError, conflict
from app.models.library import now_ms
from app.models.workspace import PortfolioRecord
from app.repositories.owned import writing
from app.schemas.portfolio import Area, Milestone, Portfolio, PortfolioSnapshot
from app.schemas.workspace import Reply
from app.tools.documents import private_text
from app.tools.orca_catalog import Unavailable, capture

LOCAL = ZoneInfo("Asia/Shanghai")


def local_day(t):
    return datetime.fromtimestamp(t / 1000, LOCAL).date()


def completed(view, area):
    return next((m for m in reversed(view.milestones) if m.holds(area)), None)


class _CompletionIndex:
    """Membership only, local to one snapshot. Keep the ordered history for actual decisions."""

    def __init__(self, milestones):
        self.groups = set()
        self.areas = set()
        for mark in milestones:
            if mark.resumed_at is not None:
                continue
            if mark.group is None:
                self.areas.add(mark.area)
            else:
                # The workspace used to record a project decision may have moved.
                self.groups.add(mark.group)

    def holds(self, area):
        return area.id in self.areas or area.group in self.groups


def choices(row):
    # A legacy resume could append the same workspace twice. Keep the latest
    # metadata in its original position, without writing on GET or ask.
    return {entry["id"]: entry for entry in row.selected}


def view_of(row):
    if not row:
        return Portfolio(revision=0)
    view = Portfolio(
        revision=row.revision, issue=row.issue or None, snapshot=row.snapshot, milestones=row.milestones
    )
    if not view.snapshot:
        return view
    inventory = {a.id: a for a in view.snapshot.areas}
    finished = _CompletionIndex(view.milestones)
    for entry in choices(row).values():
        a = Area.model_validate(entry)
        current = inventory.get(a.id)
        # A move can put an existing choice under a finished project. Preserve
        # the decision in storage, but never count it as both working and done.
        if current and finished.holds(current):
            continue
        if not current or current.archived or current.hidden:
            view.unavailable.append(a.id)
        view.selected.append(current or a)
    chosen = {a.id for a in view.selected}
    dismissed = set(row.dismissed)
    today = local_day(now_ms())
    # A source timestamp can run a few minutes ahead of the capture clock.
    # It cannot turn yesterday's snapshot into evidence about today.
    if local_day(view.snapshot.observed) != today:
        return view
    # Do not infer "working on" from "updated recently" or a default board status.
    view.suggested = [
        a.id
        for a in inventory.values()
        if not a.hidden
        and not a.archived
        and not a.independent
        and a.id not in chosen
        and a.id not in dismissed
        and not finished.holds(a)
        and a.last
        and local_day(a.last) == today
    ]
    return view


def check(row, revision):
    if (row.revision if row else 0) != revision:
        raise conflict()


def candidate(view, key, inventory=None):
    if not view.snapshot:
        raise conflict()
    hit = (
        inventory.get(key)
        if inventory is not None
        else next((a for a in view.snapshot.areas if a.id == key), None)
    )
    if not hit:
        raise AppError("not_found", "清单中没有这个工作区，请先更新。", 404)
    return hit


def editable(view, area):
    if area.archived or area.hidden or view.issue:
        raise AppError("area_unavailable", "工作区已隐藏、归档或暂时无法重新核实。", 409)


def loses_activity(previous, snapshot):
    if snapshot.activity_complete:
        return False
    if previous["activity_complete"]:
        return True
    # A second short execution feed cannot establish that a previously
    # observed standalone folder has disappeared.
    present = {a.id for a in snapshot.areas}
    return any(a.get("independent") and a["id"] not in present for a in previous["areas"])


class Catalog:
    def __init__(self, factory, source, reader=capture):
        self.db = factory
        self.source = source
        self.reader = reader
        self._lock = threading.Lock()

    def index(self, owner):
        with self.db() as db:
            return view_of(db.get(PortfolioRecord, owner))

    def update(self, owner, command):
        with self._lock:
            with self.db() as db:
                check(db.get(PortfolioRecord, owner), command.revision)
            snapshot = None
            error = ""
            try:
                snapshot = self.reader(self.source)
                if not isinstance(snapshot, PortfolioSnapshot):
                    raise Unavailable("mismatch")
            except Unavailable as exc:
                error = exc.reason
            except (ValueError, TypeError, OSError, TimeoutError):
                error = "offline"
            with writing(self.db) as db:
                row = db.get(PortfolioRecord, owner)
                check(row, command.revision)
                if row is None:
                    row = PortfolioRecord(owner_id=owner)
                    db.add(row)
                    db.flush()
                if (
                    snapshot
                    and row.snapshot
                    and (
                        (row.snapshot["groups"] and not snapshot.groups)
                        or loses_activity(row.snapshot, snapshot)
                        or snapshot.observed < row.snapshot["observed"]
                    )
                ):
                    error = "incomplete"
                if not error and snapshot:
                    row.snapshot = snapshot.model_dump(mode="json")
                    latest = {a.id: a for a in snapshot.areas}
                    row.selected = [
                        latest[old["id"]].model_dump() if old["id"] in latest else old
                        for old in choices(row).values()
                    ]
                row.issue = error
                row.revision += 1
                return view_of(row)

    def change(self, owner, command, method):
        with self._lock, writing(self.db) as db:
            row = db.get(PortfolioRecord, owner)
            check(row, command.revision)
            if row is None:
                raise conflict()
            view = view_of(row)
            method(row, view, command)
            row.revision += 1
            return view_of(row)

    def choose(self, owner, command):
        return self.change(owner, command, select_areas)

    def finish(self, owner, command):
        return self.change(owner, command, mark_done)

    def resume(self, owner, command):
        return self.change(owner, command, restart)

    def clear(self, owner, command):
        return self.change(owner, command, forget)

    def ask(self, owner, command):
        if private_text(command.question):
            raise AppError("unsafe_text", "请勿输入敏感信息。", 422)
        view = self.index(owner)
        if not view.snapshot or view.revision != command.revision:
            raise conflict()
        return answer(view, command)


def select_areas(row, view, command):
    selected = choices(row)
    visible = {a.id for a in view.selected}
    dismissed = set(row.dismissed)
    if command.action == "include":
        inventory = {a.id: a for a in view.snapshot.areas} if view.snapshot else {}
        finished = _CompletionIndex(view.milestones)
        for key in command.areas:
            a = candidate(view, key, inventory)
            editable(view, a)
            if key in selected or finished.holds(a):
                raise conflict()
            selected[key] = a.model_dump()
            dismissed.discard(key)
    else:
        for key in command.areas:
            if key not in visible:
                raise conflict()
            selected.pop(key)
            dismissed.add(key)
    row.selected = list(selected.values())
    row.dismissed = sorted(dismissed)


def mark_done(row, view, command):
    item = candidate(view, command.area)
    editable(view, item)
    if command.project_wide and not item.group:
        raise conflict()
    if private_text(command.note) or re.search(
        r"(?i)https?://|file://|[/\\](users|home|private)[/\\]|[<>]", command.note
    ):
        raise AppError("unsafe_text", "请不要在版本说明里填写链接、路径或敏感信息。", 422)
    parent = item.group if command.project_wide else None
    mark = Milestone(
        area=item.id,
        group=parent,
        name=item.parent if parent else item.name,
        status=command.status,
        release=command.release,
        released=command.released,
        note=command.note,
        confirmed_at=now_ms(),
    )
    finished = _CompletionIndex(view.milestones)
    # Check the target first. A sibling may occur earlier in the snapshot,
    # but narrowing the scope is only possible if the target itself is free.
    if finished.holds(item):
        raise AppError("completion_overlap", "当前工作区已有生效的完成记录，不能重复记录。", 409)
    covered = set()
    for area in view.snapshot.areas:
        if mark.holds(area):
            if finished.holds(area):
                raise AppError(
                    "completion_overlap",
                    "与已有完成记录重叠，整组未保存。只记当前工作区时，请再点「记录完成」，不勾选全部工作区并确认。",
                    409,
                )
            covered.add(area.id)
    row.milestones = [*row.milestones, mark.model_dump()]
    row.selected = [entry for key, entry in choices(row).items() if key not in covered]


def restart(row, view, command):
    item = candidate(view, command.area)
    editable(view, item)
    matches = [m for m in view.milestones if m.holds(item)]
    # After a move, both a workspace decision and a project decision can
    # apply. Neither can be treated as permission to undo the other.
    if len(matches) != 1 or matches[0].confirmed_at != command.confirmed_at:
        raise conflict()
    previous = matches[0]
    row.milestones = [
        {**entry, "resumed_at": now_ms()} if mark is previous else entry
        for entry, mark in zip(row.milestones, view.milestones, strict=True)
    ]
    selected = choices(row)
    selected[item.id] = item.model_dump()
    row.selected = list(selected.values())
    row.dismissed = [k for k in row.dismissed if k != item.id]


def forget(row, view, command):
    row.snapshot = None
    row.issue = ""
    row.selected = []
    row.milestones = []
    row.dismissed = []


def marked_message(m, label=None):
    tag = "已完成" if m.status == "finished" else "暂时完成"
    note = "，".join(
        filter(
            None,
            [
                m.release + " 已上线"
                if m.released and m.release
                else "已上线"
                if m.released
                else m.release,
                m.note,
            ],
        )
    )
    return f"「{label or m.name}」{tag}。" + (note.rstrip("。") + "。" if note else "")


class _Scope(NamedTuple):
    area: str | None
    group: str | None

    def covers(self, mark):
        return mark.belongs_to(self.area, self.group)


_AMBIGUOUS = _Scope(None, None)
_HISTORY = re.compile("历史|上次|之前|过去|曾经|上一个版本")
_RELEASE = re.compile("上线|发布|上架")
_COUNT = re.compile("多少|(?<!哪)几[个项]")
# workspace.js sends the same inventory shortcuts from a detail view, with an area ID.
_SHORTCUTS = {"在做哪些": "working", "哪些已完成": "finished", "今天有更新吗": "today"}
_BEFORE_NAME = re.compile(
    r"(?:[\s，,。！？、：:「『“（(]|请问|看下|看看|一下|关于|项目|工作区|之前|上次|历史|我的)$"
)
_AFTER_NAME = re.compile(
    r"[\s，,。！？?、：:」』”）)]|的?(?:项目|工作区|是否|有没|已经|已上线|已完成|已发布|还是|还有|"
    r"有无|是哪|是什么|是不是|上线|上架|上次|上一个|发布|目前|最近|现在|最新|当前|"
    r"(?:已确认|(?:还|尚|仍)?(?:没有?|未|不|待)(?:确认)?)(?:上线|发布|上架|在做|完成)|"
    r"进度|进展|状态|记录|历史|之前|过去|版本|完成|暂时|什么时候|何时|今天|正在做|在做|怎么样|到哪)"
)


def _named_scope(question, areas, groups, milestones, context):
    """Return the question without its subject, and the scope established by that subject."""
    labels = {}

    def add(name, scope):
        if name in question:
            labels.setdefault(name, set()).add(scope)

    for g in groups.values():
        if not g.hidden:
            add(g.name, _Scope(None, g.id))
    for a in areas.values():
        if a.hidden or a.name not in question:
            continue
        scope = _Scope(a.id, a.group)
        add(a.name, scope)
        if a.parent and a.parent in question:
            add(f"{a.parent}的{a.name}", scope)
            add(a.title, scope)
            first, second = (a.parent, a.name) if a.main or a.folder else (a.name, a.parent)
            add(f"{first} · {second}", scope)
    # A retired name blocks fallback to an unrelated selection. Only an
    # explicit history question may use it to look up its original owner.
    for m in milestones:
        if m.name in question:
            labels.setdefault(m.name, set())
    if not labels:
        return question, None

    # Ignore shorter names only inside the same mention, never elsewhere.
    name = max(labels, key=len)
    before, _, after = question.partition(name)
    intent = before + " " + after
    if (
        (len(name) == 1 and not context)
        or any(other not in name or other in before or other in after for other in labels)
        or (before and not _BEFORE_NAME.search(before))
        or (after and not _AFTER_NAME.match(after))
    ):
        return intent, _AMBIGUOUS
    scopes = labels[name]
    if _HISTORY.search(intent):
        for m in milestones:
            if m.name == name:
                if m.group:
                    scopes.add(_Scope(None, m.group))
                else:
                    original = areas.get(m.area)
                    scopes.add(_Scope(m.area, original.group if original else None))
    if context:
        exact = _Scope(context.id, context.group)
        if exact in scopes or _Scope(None, context.group) in scopes:
            return intent, exact
        return intent, _AMBIGUOUS
    # A project's main workspace can bear the project's own name.
    if len(scopes) == 2:
        for scope in scopes:
            if scope.area in areas and areas[scope.area].main and _Scope(None, scope.group) in scopes:
                return intent, scope
    return intent, next(iter(scopes)) if len(scopes) == 1 else _AMBIGUOUS


def _status_query(question, detail):
    """Match a whole collection condition before falling back to inventory totals."""
    if not re.search("在做|完成|上线|发布|上架", question):
        return None
    text = re.sub(r"[\s，,。！？?]", "", question)
    plural = re.search("哪些|多少|几个|几项", text)
    collective = text.endswith(("项目", "工作区")) and (not detail or "在做的项目" in text)
    if not plural and not collective:
        return None
    # Only strip the collection and count words. Unrecognised qualifiers must
    # not silently turn a conditional question into an affirmative list.
    condition = re.sub(r"有?(?:哪些|多少[个项]?|哪?几[个项])|项目|工作区|一共|总共", "", text)
    condition = re.sub(
        r"^(?:请问|现在|目前|当前|全部|所有|我(?:的)?|本人(?:的)?|是|有没有)+", "", condition
    )
    condition = condition.removesuffix("是").removesuffix("的")
    # Positive confirmation may qualify any status, but never remove a
    # preceding negation or a condition from the middle of the question.
    condition = re.sub(r"^(?:已(?:经)?)?确认过?(?=已|正|在做|完成|暂时|上线|发布|上架)", "", condition)
    if re.fullmatch(r"(?:已(?:经)?|正|还)?在做", condition):
        return "working"
    if re.fullmatch(r"(?:已(?:经)?|暂时)?完成了?", condition):
        return "settled" if "暂时" in condition else "finished"
    if re.fullmatch(r"(?:还|尚|仍)?(?:没有?|未|不)(?:在做|完成)", condition):
        return "no_evidence"
    # An explicit completion constraint can accompany a release question.
    condition = re.sub(r"^(?:已(?:经)?)?完成了?的?(?:但是?|却|而|且|并且|并|又)?", "", condition)
    condition = _RELEASE.sub("上线", condition)
    if re.fullmatch(r"(?:已(?:经)?)?(?:确认已?)?上线了?", condition):
        return "released"
    pending = r"(?:还|尚|仍)?(?:没有?|未|待)(?:确认|核实)?"
    if re.fullmatch(rf"{pending}(?:是否|已)?上线|上线(?:状态)?{pending}", condition):
        return "unconfirmed"
    if collective or (plural and re.search("项目|工作区|哪些$|几个$|几项$|多少$", text)):
        return "no_evidence"
    if not detail and re.search("未|没|不|待确认|但|且", text):
        return "no_evidence"
    return None


def _inventory_query(question, detail):
    """Only explicit collection questions can expand a detail view's scope."""
    if re.search(r"这个|这项|选中|(?:当前的?|该|本|此)(?:项目|工作区)", question):
        return None
    status = _status_query(question, detail)
    if status:
        return status
    if not detail and re.search("在做什么|正在做|在做的?项目|手上|进行中.*项目", question):
        return "working"
    if re.search("全部项目|多少个项目|几个项目|多少.*工作区|项目总数", question):
        return "total"
    if not detail and re.search("总共|总体|一共", question):
        return "total"
    if not detail and re.fullmatch(r"已(?:完成|上线)的?[？?。 ]*", question):
        return "released" if "上线" in question else "finished"
    if re.fullmatch(r"今日活动[？?。]?", question.strip()) or (
        (not detail or "哪些" in question) and re.search("今天.*(?:活动|更新|做过)|今日活动", question)
    ):
        return "today"
    return None


def answer(view, body):
    question = body.question
    snap = view.snapshot
    selected = {a.id for a in view.selected}
    observed = datetime.fromtimestamp(snap.observed / 1000, LOCAL)
    evidence = f"本人核对记录与本机 Orca 清单 · {observed:%Y-%m-%d %H:%M}"

    def reply(message):
        basis = evidence
        if view.issue:
            message = "以下是上次保存的清单。" + message
            basis += " · 本次未能完整核对"
        if not snap.activity_complete:
            basis += " · 执行记录不完整"
        return Reply(answer=message, evidence=basis)

    if re.search("帮我|标为|移除|删掉|加入|改为|改成|换成|跟进一下|发给", question):
        return reply("这条消息没有改动清单。请在对应项目上选择操作并确认。")

    areas = {a.id: a for a in snap.areas}
    item = candidate(view, body.area, areas) if body.area else None
    groups = {g.id: g for g in snap.groups}
    summary = _SHORTCUTS.get(question.strip().rstrip("？?。"))
    scope = None
    if not summary:
        question, scope = _named_scope(question, areas, groups, view.milestones, item)
        if scope == _AMBIGUOUS:
            return reply("有同名项或无法确定归属，请在全部项目里选定对应工作区。")
        if not scope:
            summary = _inventory_query(question, item is not None)

    def describe(m):
        if m.group:
            label = groups[m.group].name if m.group in groups else None
        else:
            label = areas[m.area].title if m.area in areas else None
        return marked_message(m, label or f"{m.name}（旧记录）")

    def result(m):
        text = describe(m)
        if _RELEASE.search(question) and not m.released:
            text += "是否上线还没有确认。"
        if "版本" in question and not m.release:
            text += "没有记录版本号。"
        return text

    if summary == "no_evidence":
        return reply("现有记录不足，无法按这些条件可靠列出或统计。")
    if summary == "working":
        if _COUNT.search(question):
            return reply(f"你确认在做的工作区有 {len(view.selected)} 项。")
        if not view.selected:
            return reply("还没有确认在做的项目。可从全部项目里选择。")
        unavailable = set(view.unavailable)
        labels = [a.title + ("（待重新匹配）" if a.id in unavailable else "") for a in view.selected]
        return reply(f"你确认在做的有 {len(labels)} 项，" + "、".join(labels) + "。")
    if summary == "total":
        folders = sum(a.independent for a in snap.areas)
        extra = f"另有 {folders} 个独立工作区。"
        if not snap.activity_complete:
            extra = f"另查到 {folders} 个独立工作区，可能有遗漏。"
        return reply(
            f"本机 Orca 登记了 {len(snap.groups)} 个项目，关联 {sum(not a.independent for a in snap.areas)} 个工作区。"
            + extra
            + f"你确认在做的有 {len(selected)} 项。"
        )
    if summary in {"finished", "settled", "released", "unconfirmed"}:
        marks = [
            m
            for m in reversed(view.milestones)
            if m.resumed_at is None
            and (summary != "settled" or m.status == "settled")
            and (summary != "released" or m.released)
            and (summary != "unconfirmed" or not m.released)
        ]
        qualifier = {
            "released": "已确认上线",
            "unconfirmed": "尚未确认上线",
            "settled": "暂时完成",
        }.get(summary, "完成")
        caution = "没有上线确认，不能据此断定未上线。" if summary == "unconfirmed" else ""
        if _COUNT.search(question):
            whole = sum(m.group is not None for m in marks)
            return reply(
                f"{qualifier}的记录有 {len(marks)} 项。"
                f"其中 {whole} 项针对整个项目，{len(marks) - whole} 项只针对工作区。" + caution
            )
        if not marks:
            if summary == "unconfirmed":
                return reply("当前完成记录里没有待确认上线的项。其他项目是否上线，证据不足。")
            return reply(f"没有对应的{qualifier}记录。")
        return reply((caution + "\n" if caution else "") + "\n".join(describe(m) for m in marks))
    if summary == "today":
        day = local_day(now_ms())
        evidence = f"上海日期 {day} · 本机清单 {observed:%Y-%m-%d %H:%M}"
        if observed.date() != day:
            return reply(
                f"清单读取于 {observed:%Y-%m-%d %H:%M}，无法确认今天的活动。可点「更新清单」核对。"
            )
        titles = [
            a.title
            for a in snap.areas
            if a.last and local_day(a.last) == day and not (a.independent or a.archived or a.hidden)
        ]
        partial = view.issue or not snap.activity_complete
        caution = "活动记录不完整，无法确认今天的全部活动。" if partial else ""
        if not titles:
            return reply(caution or "这份清单没有今天的活动记录。")
        lead = "今天已知有活动的工作区包括" if partial else "今天有活动的工作区包括"
        labels = "、".join(titles[:10]) + ("等" if len(titles) > 10 else "")
        return reply(lead + labels + "。活动不代表项目仍在做。" + caution)
    if not scope and not item:
        return reply("请先选定工作区，或问我在做、已完成、全部项目和今天的活动。")
    scope = scope or _Scope(item.id, item.group)
    item = areas.get(scope.area)
    current = []
    previous = None
    for m in reversed(view.milestones):
        if not scope.covers(m):
            continue
        if m.resumed_at is None:
            current.append(m)
        else:
            previous = previous or m
    if previous and (
        _HISTORY.search(question) or (not current and re.search("版本|发布|上线", question))
    ):
        note = "旧记录不能证明当前是否上线。" if _RELEASE.search(question) and not current else ""
        return reply("上次记录中，" + describe(previous) + "之后已重新开始。" + note)
    if len(current) > 1:
        # A moved workspace can have its own record and belong to a project
        # with a separate decision. Neither supersedes the other.
        return reply(
            "\n".join(("整个项目 · " if m.group else "工作区 · ") + result(m) for m in current)
        )
    if current:
        return reply(result(current[0]))
    if not item:
        return reply("没有对应的项目完成记录，请在全部项目里选定具体工作区。")
    title = item.title
    status = "已由你标为在做" if item.id in selected else "尚未标为在做"
    activity = (
        datetime.fromtimestamp(item.last / 1000, LOCAL).strftime("%Y-%m-%d %H:%M") if item.last else ""
    )
    return reply(
        f"「{title}」{status}。"
        + ("没有对应的上线确认，无法判断是否上线。" if _RELEASE.search(question) else "")
        + ("没有对应的完成记录，无法判断是否完成。" if "完成" in question else "")
        + ("最近活动为 " + activity + "。" if activity else "")
        + "只有清单信息，无法由此核实开发阶段、交付内容或下一步。"
    )
