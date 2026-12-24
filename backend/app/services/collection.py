"""Calculate recurring slots without opening a source or invoking any external service."""

from datetime import datetime, time, timedelta

from app.schemas.collection import Plan
from app.services.research import SHANGHAI

HOUR_MS = 3_600_000


def calendar_date(stamp):
    return datetime.fromtimestamp(stamp // 1000, SHANGHAI).date()


def upcoming(plan: Plan, now: int, *, anchor: int | None = None, count: int = 3) -> list[int]:
    """Return instants strictly after now. Interval steps remain aligned after a delay."""
    if plan.mode == "manual":
        return []
    if plan.mode == "interval":
        period = plan.hours * HOUR_MS
        origin = now if anchor is None else anchor
        first = origin + ((now - origin) // period + 1) * period
        return [first + n * period for n in range(count)]

    date = calendar_date(now)
    result = []
    for offset in range(count * 7 + 1):
        day = date + timedelta(days=offset)
        if day.isoweekday() not in plan.days:
            continue
        for value in plan.times:
            at = datetime.combine(day, time.fromisoformat(value), tzinfo=SHANGHAI)
            stamp = int(at.timestamp()) * 1000
            if stamp > now:
                result.append(stamp)
                if len(result) == count:
                    return result
    return result


def initial(plan: Plan, now: int) -> int | None:
    return None if plan.mode == "manual" else upcoming(plan, now, count=1)[0]


def reserve_slot(plan: Plan, due: int | None, now: int) -> tuple[int | None, int | None]:
    """Coalesce missed slots, never backfill a calendar day that the user did not select."""
    if due is None or due > now or plan.mode == "manual":
        return None, due
    if plan.mode == "fixed" and calendar_date(due) != calendar_date(now):
        midnight = (
            int(datetime.combine(calendar_date(now), time.min, tzinfo=SHANGHAI).timestamp()) * 1000
        )
        due = upcoming(plan, midnight - 1, count=1)[0]
        if due > now:
            return None, due
    return due, upcoming(plan, now, anchor=due, count=1)[0]
