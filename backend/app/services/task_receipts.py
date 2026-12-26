"""Local receipt ledger. The caller checks the task and grant in the same write transaction."""

import re
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError, conflict
from app.models.task_receipts import TaskReceipt as Receipt

MAX_PARTS = 10_000
MAX_PAGE = 100


def _check_number(value, minimum=1, maximum=MAX_PARTS):
    if type(value) is not int or not minimum <= value <= maximum:
        raise AppError("invalid_receipt", "请核对片号、总片数和分页范围。")


def _scope(owner_id, task_id):
    return Receipt.owner_id == owner_id, Receipt.task_id == task_id


def _find(session, scope, part):
    _check_number(part)
    return session.scalar(
        select(Receipt).where(*scope, Receipt.part == part).execution_options(populate_existing=True)
    )


@dataclass
class _State:
    total: int | None
    received: int
    last: int
    conflicts: int
    last_conflict: int
    version: int


def _state(session, scope):
    # Read metadata only. A rejected addition stays as a tombstone for replay protection.
    accepted = Receipt.quote.is_not(None)
    pending = Receipt.pending.is_not(None)
    query = select(
        func.max(Receipt.total),
        func.count(case((accepted, 1))),
        func.coalesce(func.max(case((accepted, Receipt.part))), 0),
        func.count(case((pending, 1))),
        func.coalesce(func.max(case((pending, Receipt.part))), 0),
        func.coalesce(func.sum(Receipt.version), 0),
    ).where(*scope)
    return _State(*session.execute(query).one())


def _page(session, scope, state, after=0, limit=MAX_PAGE):
    known = state.total or state.last
    end = min(after + limit, max(known, state.last_conflict))
    holes = set(range(after + 1, min(end, known) + 1))
    conflicts = []
    if end > after:
        query = (
            select(Receipt.part, Receipt.quote.is_not(None), Receipt.pending.is_not(None))
            .where(*scope, Receipt.part > after, Receipt.part <= end)
            .order_by(Receipt.part)
        )
        for part, received, pending in session.execute(query):
            if received:
                holes.discard(part)
            if pending:
                conflicts.append(part)
    return {
        "received": state.received,
        "missing": sorted(holes),
        "total": state.total,
        "complete": state.received == state.total and not state.conflicts,
        "conflicts": state.conflicts,
        "conflict_parts": conflicts,
        "after": after,
        "next_after": end if end < max(known, state.last_conflict) else None,
        "missing_count": known - state.received,
        "version": state.version,
    }


def progress(
    session: Session, owner_id: str, task_id: str, after: int = 0, limit: int = MAX_PAGE
) -> dict:
    """Page by part number. Without a total, list only holes up to the last received part."""
    _check_number(after, 0)
    _check_number(limit, 1, MAX_PAGE)
    scope = _scope(owner_id, task_id)
    return _page(session, scope, _state(session, scope), after, limit)


def _original(row, total):
    if row.quote is None:
        return None
    return {"quote": row.quote, "locator": row.locator, "total": total}


def _declared(row):
    # A later total correction in another slot must not turn an exact replay into a new conflict.
    for entry in reversed(row.history):
        if "accepted_total" in entry:
            return entry["accepted_total"]
    return None


def _seen_declaration(row, candidate):
    """Match declarations to the content and locator in force at the time."""
    if candidate["total"] is None:
        return False
    quote, locator = row.quote, row.locator
    for event in reversed(row.history):
        if (
            event.get("accepted_total") == candidate["total"]
            and quote == candidate["quote"]
            and locator == candidate["locator"]
        ):
            return True
        if event.get("choice") == "incoming":
            previous = event["discarded"]
            if previous is None:
                break
            quote, locator = previous["quote"], previous["locator"]
    return False


def _replayed(row, candidate):
    for entry in row.history:
        discarded = entry.get("discarded")
        if (
            discarded
            and discarded["quote"] == candidate["quote"]
            and discarded["locator"] == candidate["locator"]
            and candidate["total"] in (None, discarded["total"], entry.get("discarded_total"))
        ):
            return True
    return False


def _report(page, duplicate=False):
    return {**page, "duplicate": duplicate, "conflict": bool(page["conflicts"])}


def accept(
    session: Session,
    owner_id: str,
    task_id: str,
    part: int,
    total: int | None,
    quote: str,
    locator: str,
) -> dict:
    """Accept one local report or stage one competing version. Never replace a pending candidate."""
    _check_number(part)
    if total is not None:
        _check_number(total, part)
    if (
        not isinstance(quote, str)
        or not 1 <= len(quote) <= 65536
        or not quote.strip()
        or "\0" in quote
        or re.search(r"[\ud800-\udfff]", quote)
    ):
        raise AppError("invalid_receipt", "请提供有效的分片原文。")
    if (
        not isinstance(locator, str)
        or not 1 <= len(locator) <= 512
        or not locator.strip()
        or not locator.isprintable()
    ):
        raise AppError("invalid_receipt", "请提供有效的分片定位。")
    scope = _scope(owner_id, task_id)
    row = _find(session, scope, part)
    state = _state(session, scope)
    candidate = {"total": total, "quote": quote, "locator": locator}
    same = row is not None and row.quote == quote and row.locator == locator
    if row is not None:
        seen = _seen_declaration(row, candidate)
        if same and total == state.total and total is not None and not seen:
            # A new declaration for an unchanged part is not a new part or a new decision.
            row.history = [*row.history, {"accepted_total": total}]
            session.flush()
        if (
            (same and total in (None, state.total))
            or seen
            or candidate == row.pending
            or _replayed(row, candidate)
        ):
            return _report(_page(session, scope, state), True)
        if row.pending is not None:
            raise AppError("receipt_pending", "此片已有两个版本，请先核对。", 409)
        row.touch()
    else:
        row = Receipt(owner_id=owner_id, task_id=task_id, part=part)
        session.add(row)
    if (
        (row.quote is not None and not same)
        or (state.total is not None and (part > state.total or total not in (None, state.total)))
        or (total is not None and total < state.last)
    ):
        row.pending = candidate
        state.conflicts += 1
        state.last_conflict = max(state.last_conflict, part)
    else:
        if row.quote is None:
            state.received += 1
            state.last = max(state.last, part)
        row.quote = quote
        row.locator = locator
        if total is not None:
            row.history = [*(row.history or []), {"accepted_total": total}]
        if state.total is None and total is not None:
            row.total = state.total = total
    session.flush()
    state.version += 1
    return _report(_page(session, scope, state))


def detail(session: Session, owner_id: str, task_id: str, part: int) -> dict:
    scope = _scope(owner_id, task_id)
    _check_number(part)
    if (
        session.scalar(select(Receipt.part).where(*scope, Receipt.pending.is_not(None)).limit(1))
        is not None
    ):
        raise AppError("receipt_pending", "请先处理此任务的分片争议。", 409)
    row = _find(session, scope, part)
    if row is None or row.quote is None:
        raise AppError("receipt_missing", "没有可查看的分片。", 404)
    return {"part": part, "quote": row.quote, "locator": row.locator}


def _pending(session, scope, part):
    row = _find(session, scope, part)
    if row is None or row.pending is None:
        raise AppError("receipt_dispute_missing", "没有待核对的分片。", 404)
    return row


def dispute(session: Session, owner_id: str, task_id: str, part: int) -> dict:
    scope = _scope(owner_id, task_id)
    row = _pending(session, scope, part)
    state = _state(session, scope)
    return {
        "part": part,
        "version": state.version,
        "original": _original(row, state.total),
        "incoming": dict(row.pending),
    }


def resolve(
    session: Session,
    owner_id: str,
    task_id: str,
    part: int,
    choice: Literal["original", "incoming"],
    version: int,
) -> dict:
    """Explicitly choose against a task-wide revision, retaining rejected versions for deduplication."""
    if choice not in ("original", "incoming"):
        raise AppError("invalid_choice", "请选择保留原版或采用新版。")
    scope = _scope(owner_id, task_id)
    state = _state(session, scope)
    if type(version) is not int or version != state.version:
        raise conflict()
    row = _pending(session, scope, part)
    decision = {
        "version": version,
        "choice": choice,
        "discarded": row.pending,
        "previous_total": state.total,
    }
    if choice == "incoming":
        incoming = row.pending
        new_total = incoming["total"] if incoming["total"] is not None else state.total
        if new_total is not None and new_total < max(state.last, part):
            raise AppError(
                "receipt_total_conflict", "总数小于已收或本次片号，请保留原版并核对总数。", 409
            )
        decision.update(
            discarded=_original(row, state.total),
            discarded_total=_declared(row),
            accepted_total=incoming["total"],
        )
        if new_total != state.total:
            if state.total is None:
                row.total = new_total
            else:
                anchor = session.scalars(
                    select(Receipt).where(*scope, Receipt.total.is_not(None))
                ).one()
                anchor.total = new_total
                if anchor is not row:
                    anchor.touch()
        row.quote = incoming["quote"]
        row.locator = incoming["locator"]
    row.history = [*row.history, decision]
    row.pending = None
    row.touch()
    session.flush()
    return _report(progress(session, owner_id, task_id))
