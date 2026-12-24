"""A local Orca inventory and a separate set of user choices. Never follows or imports content."""

import re
import threading
from datetime import datetime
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


def view_of(row):
    if not row:
        return Portfolio(revision=0)
    view = Portfolio(
        revision=row.revision, issue=row.issue or None, snapshot=row.snapshot, milestones=row.milestones
    )
    if not view.snapshot:
        return view
    inventory = {a.id: a for a in view.snapshot.areas}
    for entry in row.selected:
        a = Area.model_validate(entry)
        current = inventory.get(a.id)
        if not current or current.archived or current.hidden:
            view.unavailable.append(a.id)
        view.selected.append(current or a)
    chosen = {a.id for a in view.selected}
    today = local_day(now_ms())
    # Do not infer "working on" from "updated recently" or a default board status.
    view.suggested = [
        a.id
        for a in inventory.values()
        if not a.hidden
        and not a.archived
        and not a.independent
        and a.id not in chosen
        and not completed(view, a)
        and a.id not in row.dismissed
        and a.last
        and local_day(a.last) == today
    ]
    return view


def check(row, revision):
    if (row.revision if row else 0) != revision:
        raise conflict()


def candidate(view, key):
    if not view.snapshot:
        raise conflict()
    hit = next((a for a in view.snapshot.areas if a.id == key), None)
    if not hit:
        raise AppError("not_found", "清单中没有这个工作区，请先更新。", 404)
    return hit


def editable(view, area):
    if area.archived or area.hidden or view.issue:
        raise AppError("area_unavailable", "工作区已隐藏、归档或暂时无法重新核实。", 409)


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
                        or (row.snapshot["activity_complete"] and not snapshot.activity_complete)
                        or snapshot.observed < row.snapshot["observed"]
                    )
                ):
                    error = "incomplete"
                if not error and snapshot:
                    row.snapshot = snapshot.model_dump(mode="json")
                    latest = {a.id: a for a in snapshot.areas}
                    row.selected = [
                        latest[old["id"]].model_dump() if old["id"] in latest else old
                        for old in row.selected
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
    selected = {a.id: a for a in view.selected}
    dismissed = set(row.dismissed)
    for key in command.areas:
        if command.action == "include":
            a = candidate(view, key)
            editable(view, a)
            if key in selected or completed(view, a):
                raise conflict()
            selected[key] = a
            dismissed.discard(key)
        else:
            if key not in selected:
                raise conflict()
            selected.pop(key)
            dismissed.add(key)
    row.selected = [x.model_dump() for x in selected.values()]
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
    if any(completed(view, a) for a in view.snapshot.areas if mark.holds(a)):
        raise conflict()
    row.milestones = [*row.milestones, mark.model_dump()]
    row.selected = [x.model_dump() for x in view.selected if not mark.holds(x)]


def restart(row, view, command):
    item = candidate(view, command.area)
    editable(view, item)
    previous = completed(view, item)
    if not previous or previous.confirmed_at != command.confirmed_at:
        raise conflict()
    previous.resumed_at = now_ms()
    row.milestones = [m.model_dump() for m in view.milestones]
    row.selected = [*row.selected, item.model_dump()]
    row.dismissed = [k for k in row.dismissed if k != item.id]


def forget(row, view, command):
    row.snapshot = None
    row.issue = ""
    row.selected = []
    row.milestones = []
    row.dismissed = []


def marked_message(m):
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
    return f"「{m.name}」{tag}。" + (note.rstrip("。") + "。" if note else "")


def answer(view, body):
    question = body.question
    snap = view.snapshot
    selected = {a.id for a in view.selected}
    evidence = "本人核对记录与本机 Orca 清单"

    def reply(message):
        if view.issue:
            message = "以下是上次保存的清单。" + message
        return Reply(answer=message, evidence=evidence)

    if re.search("帮我|标为|移除|删掉|加入|改为|改成|换成|跟进一下|发给", question):
        return reply("这条消息没有改动清单。请在对应项目上选择操作并确认。")

    def result(m):
        text = marked_message(m)
        if re.search("发布|上线|上架", question) and not m.released:
            text += "是否上线还没有确认。"
        if "版本" in question and not m.release:
            text += "没有记录版本号。"
        return text

    marks = [m for m in reversed(view.milestones) if m.resumed_at is None]
    by_name = [m for m in marks if m.name in question]
    if by_name:
        return reply("\n".join(result(m) for m in by_name))
    if re.search(
        "在做哪些|在做什么|哪些.*在做|在做几个|几个.*在做|正在做|手上|进行中.*项目|在做的项目|在做项目",
        question,
    ):
        if not view.selected:
            return reply("还没有确认在做的项目。可从全部项目里选择。")
        labels = [
            a.title + ("（待重新匹配）" if a.id in view.unavailable else "") for a in view.selected
        ]
        return reply(f"你确认在做的有 {len(labels)} 项，" + "、".join(labels) + "。")
    if re.search("总共|总体|全部项目|一共|多少个项目|几个项目|多少.*工作区|项目总数", question):
        return reply(
            f"本机 Orca 登记了 {len(snap.groups)} 个项目，关联 {sum(not a.independent for a in snap.areas)} 个工作区。"
            + f"另有 {sum(a.independent for a in snap.areas)} 个独立工作区。你确认在做的有 {len(selected)} 项。"
        )
    if re.search("哪些.*完成|完成.*哪些|已完成的项目|已上线的|哪些.*上线", question):
        if "上线" in question:
            marks = [m for m in marks if m.released]
        return reply("\n".join(marked_message(m) for m in marks) or "没有对应的完成记录。")
    if re.search("今天.*(?:动|更新|做过)|今日活动", question):
        day = local_day(now_ms())
        titles = [
            a.title
            for a in snap.areas
            if a.last and local_day(a.last) == day and not (a.independent or a.archived or a.hidden)
        ]
        return reply(
            (
                "今天有活动的工作区包括"
                + "、".join(titles[:10])
                + ("等" if len(titles) > 10 else "")
                + "。活动不代表项目仍在做。"
            )
            if titles
            else "这份清单没有今天的活动记录。"
        )
    item = candidate(view, body.area) if body.area else None
    matches = [a for a in snap.areas if not a.hidden and len(a.name) >= 2 and a.name in question]
    if len(matches) == 1:
        item = matches[0]
    if len(matches) > 1 and (not item or item not in matches):
        return reply("有同名工作区，请在全部项目里先选定对应项。")
    if not item:
        return reply("请先选定工作区，或问我在做、已完成、全部项目和今天的活动。")
    m = completed(view, item)
    if m:
        return reply(result(m))
    previously = next(
        (
            m
            for m in reversed(view.milestones)
            if m.resumed_at and (m.area == item.id or (m.group and m.group == item.group))
        ),
        None,
    )
    if previously and re.search("版本|历史|上次|发布|上线", question):
        return reply("上次记录中，" + marked_message(previously) + "之后已重新开始。")
    title = item.title
    status = "已由你标为在做" if item.id in selected else "尚未标为在做"
    activity = (
        datetime.fromtimestamp(item.last / 1000, LOCAL).strftime("%Y-%m-%d %H:%M") if item.last else ""
    )
    return reply(
        f"「{title}」{status}。"
        + ("最近活动为 " + activity + "。" if activity else "")
        + "只有清单信息，无法由此核实开发阶段、交付内容或下一步。"
    )
