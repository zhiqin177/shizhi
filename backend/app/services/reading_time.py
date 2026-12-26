"""Keep a date-only or fallback timestamp distinct from an exact publication minute."""

from app.schemas.reading_time import ReadingTime
from app.tools.daily import local

_LABELS = {"daily": "日报", "record": "本机记录", "confirmed": "摘要确认", "original": "原文"}


def reading_time(stamp, today, *, basis, stated_time=False):
    if not stamp or stamp < 0:
        return ReadingTime()
    try:
        value = local(stamp)
    except (ValueError, OSError, OverflowError):
        return ReadingTime()
    # A date in a digest can itself have been converted to midnight for sorting.
    # Publication minutes require explicit proof even when the stored hour is nonzero.
    if basis == "original":
        precise = stated_time
    elif basis == "daily":
        precise = any((value.hour, value.minute, value.second, value.microsecond))
    else:
        precise = True
    year = "" if today and today.year == value.year else f"{value.year} 年 "
    label = f"{_LABELS[basis]} · {year}{value.month} 月 {value.day} 日"
    return ReadingTime(
        basis=basis,
        precision="minute" if precise else "day",
        datetime=value.isoformat(timespec="minutes") if precise else value.date().isoformat(),
        label=label + (value.strftime(" %H:%M") if precise else ""),
    )
