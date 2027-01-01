"""A dated read is a one-time selection inside an existing source grant."""

from dataclasses import replace
from datetime import date, timedelta

from sqlalchemy import literal_column, select

from app.core.errors import AppError
from app.models.library import SyncRun
from app.schemas.intake import IntakeReceipt
from app.services import sources
from app.tools import daily
from app.tools.documents import ReadIssue

DAYS = {"last_7_days": 7, "last_30_days": 30}
SUPPORTED = {
    *daily.KINDS,
    *sources.APP_HISTORY,
    *sources.AI_FILES,
    "reports",
    "orca",
    "orca_export",
    "grok_export",
}
AFTER = "initial_intake_after"


def resolve(choice, now, source):
    if source.kind not in SUPPORTED:
        raise AppError("invalid_scope", "此来源不支持按日期收录。", 422)
    today = daily.local(now).date()
    if choice.anchor_date is not None and choice.anchor_date != today:
        raise AppError("date_changed", "日期已变，请重新核对收录时间。", 409)
    start = choice.start_date
    end = choice.end_date or today
    if choice.mode in DAYS:
        start = today - timedelta(days=DAYS[choice.mode] - 1)
    if end > today:
        raise AppError("invalid_date", "收录日期不能晚于今天。", 422)
    limited = False
    if source.kind in daily.KINDS and "daily_since" in source.checkpoint:
        # Reopening a paused source creates a hard floor, even for "all".
        try:
            floor = date.fromisoformat(source.checkpoint["daily_since"])
        except (TypeError, ValueError):
            raise AppError("invalid_grant", "请重新核对来源的读取范围。", 409) from None
        if end < floor:
            raise AppError("outside_grant", "所选日期早于恢复授权的日期，请重新选择。", 409)
        if start is None or start < floor:
            start, limited = floor, True
    return IntakeReceipt(
        mode=choice.mode, start_date=start, end_date=end, as_of=now, limited_by_grant=limited
    )


def reserve(db, source, choice, now, *, first):
    window = resolve(choice, now, source)
    if first:
        # A later ordinary check must not silently undo a new user's limited first
        # import. An explicitly chosen wider backfill is still possible.
        # Daily sources already start on the grant day. Let their ordinary
        # reader acknowledge that day again, including late numbered parts.
        if choice.mode != "all" and (
            source.kind not in daily.KINDS or window.end_date < daily.local(now).date()
        ):
            source.checkpoint = {**source.checkpoint, AFTER: now}
        source.last_attempt = now
        return window, None
    previous = db.scalar(
        select(SyncRun)
        .where(
            SyncRun.owner_id == source.owner_id,
            SyncRun.source_id == source.id,
            SyncRun.intake_window.is_not(None),
        )
        .order_by(SyncRun.created_at.desc(), literal_column("rowid").desc())
        .limit(1)
    )
    if previous is None or not previous.intake_cursor:
        return window, None
    cursor = previous.intake_cursor
    previous.intake_cursor = None
    if previous.source_version == source.version and previous.state in (
        "interrupted",
        "partial",
        "failed",
    ):
        prior = IntakeReceipt.model_validate(previous.intake_window)
        if (prior.mode, prior.start_date, prior.end_date) == (
            window.mode,
            window.start_date,
            window.end_date,
        ) and prior.as_of <= now:
            # A resumed job continues precisely the original snapshot. Never
            # advance its clock while reusing earlier file signatures.
            window.resumed = True
            window.as_of = prior.as_of
            return window, cursor
    return window, None


def scoped(db, task, source):
    if task.intake_window is not None:
        # All consumers below operate on a detached source. The ordinary
        # scheduler's signatures, pending groups and retry order stay untouched.
        db.expunge(source)
        source.checkpoint = task.intake_cursor or {}
    return source


def persist(task, source, window):
    if window is not None:
        task.intake_window = window.model_dump(mode="json")
        task.intake_cursor = source.checkpoint


class Selection:
    def __init__(self, task, source):
        self.window = None
        self.after = source.checkpoint.get(AFTER, 0)
        if task.intake_window is not None:
            self.window = IntakeReceipt.model_validate(task.intake_window)
            if self.window.as_of > task.created_at or task.scheduled_for is not None:
                raise ReadIssue("paused")
            self.after = 0

    def contains(self, stamp, *, count=True):
        w = self.window
        if w is None:
            return not self.after or stamp > self.after
        if not stamp:
            if count:
                w.undated += 1
            return w.start_date is None
        if 0 < stamp <= w.as_of:
            day = daily.local(stamp).date()
            if (w.start_date is None or w.start_date <= day) and day <= w.end_date:
                return True
        if count:
            w.outside += 1
        return False

    def questions(self, records):
        if not self.window and not self.after:
            return records
        selected = []
        for row in records:
            if not self.contains(row.question_at):
                continue
            if (
                self.window
                and (row.body or row.answer_at)
                and not self.contains(row.answer_at, count=False)
            ):
                self.window.answers_withheld += 1
                row = replace(row, body="", missing="incomplete", answer_at=0)
            selected.append(row)
        return selected
