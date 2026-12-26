"""Explicit local preferences only. Queries, clicks and materials never update this table."""

from sqlalchemy import case, func, or_, select

from app.core.errors import AppError
from app.models.insights import Preference
from app.repositories.audit import log
from app.schemas.insights import Options, Preferences
from app.tools.documents import private_text

DEFAULT_DAYS = 7


def get(db, owner):
    return db.scalar(select(Preference).where(Preference.owner_id == owner))


def current(db, owner, as_of=None):
    row = get(db, owner)
    if (
        not row
        or row.paused
        or row.confirmed_at is None
        or (as_of is not None and row.updated_at > as_of)
    ):
        return Options()
    return Options(prefer=row.prefer, reduce=row.reduce, days=row.days)


def horizon(options):
    return DEFAULT_DAYS if options.days is None else options.days


def view(row):
    if not row or row.confirmed_at is None:
        return Preferences(default_days=DEFAULT_DAYS, version=row.version if row else 0)
    return Preferences(
        prefer=row.prefer,
        reduce=row.reduce,
        days=row.days,
        version=row.version,
        state="paused" if row.paused else "active",
        confirmed_at=row.confirmed_at,
        basis="本人手动填写并确认，仅保存在这台电脑。",
        default_days=DEFAULT_DAYS,
    )


def change(db, owner, data, action, now):
    row = get(db, owner)
    if data.version != (row.version if row else 0):
        raise AppError("stale_version", "设置有变化，请刷新后再确认。", 409)
    if action != "save" and (not row or row.confirmed_at is None):
        raise AppError("empty_preferences", "还没有保存过偏好。", 409)
    if row is None:
        row = Preference(owner_id=owner, version=0, created_at=now)
        db.add(row)
    if action == "save":
        if any(private_text(v) for v in data.prefer + data.reduce):
            raise AppError("sensitive", "请勿在阅读主题里填写凭据。", 422)
        row.prefer, row.reduce, row.days = data.prefer, data.reduce, data.days
        row.confirmed_at = now
        row.paused = False
    elif action == "clear":
        row.prefer, row.reduce, row.days = [], [], None
        row.confirmed_at = None
        row.paused = False
    elif action == "pause":
        row.paused = data.paused
        action = "pause" if data.paused else "resume"
    else:
        raise ValueError("unsupported action")
    row.version += 1
    row.updated_at = now
    log(db, owner, "preferences", action)
    return view(row)


def order(options, *columns):
    """SQL literal substring matches, before pagination. No wildcard syntax or hidden exclusions."""
    if not options or not (options.prefer or options.reduce):
        return ()
    terms = []
    # Match the home feed when one item contains both a broad interest and
    # a topic the reader explicitly asked to see less often. CASE uses first match.
    for words, score in ((options.reduce, 2), (options.prefer, 0)):
        if words:
            terms.append(
                (
                    or_(
                        *(
                            func.instr(func.lower(column), word.lower()) > 0
                            for word in words
                            for column in columns
                        )
                    ),
                    score,
                )
            )
    return (case(*terms, else_=1),)
