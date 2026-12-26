"""Receipt state for explicitly numbered deliveries, scoped to one authorized source."""

from app.tools.documents import ReadIssue

MAX_PARTS = 10_000
MAX_GROUPS = 128


def _incomplete(row):
    return row["conflict"] or not row["total"] or row["received"] < row["total"]


def _open(checkpoint, today):
    since = checkpoint.get("daily_since", "")
    for group, row in checkpoint.get("daily_progress", {}).items():
        if since <= row["day"] <= today and _incomplete(row):
            yield group, row


def pending(checkpoint, today):
    """Cheap due check. Do not expand part numbers on every scheduler poll."""
    return next(_open(checkpoint, today), None) is not None


def missing_count(checkpoint, today):
    """Return known holes without enumerating potentially thousands of part numbers."""
    return sum(
        max(row["total"], int(row["parts"], 16).bit_length()) - row["received"]
        for _, row in _open(checkpoint, today)
    )


def gaps(checkpoint, today):
    """Only confirmed holes are listed. A contiguous prefix is not proof of completion."""
    result = []
    for group, row in _open(checkpoint, today):
        bits = int(row["parts"], 16)
        end = max(row["total"], bits.bit_length())
        result.append(
            {
                "group": group,
                "day": row["day"],
                "total": row["total"],
                "received": row["received"],
                "missing": [n for n in range(1, end + 1) if not bits & (1 << (n - 1))],
                "conflict": row["conflict"],
            }
        )
    return result


def allows_late(checkpoint, report, day):
    """An old day only admits missing parts within an already-open, still-authorized group."""
    if not report.group or day < checkpoint.get("daily_since", ""):
        return False
    row = checkpoint.get("daily_progress", {}).get(report.group)
    if not row or row["day"] != day or not _incomplete(row):
        return False
    if not 1 <= report.part <= MAX_PARTS:
        return False
    # A retransmission can clarify a previously unspecified total.
    seen = int(row["parts"], 16) & (1 << (report.part - 1))
    return not seen or bool(report.total and not row["total"])


def record(checkpoint, report, day):
    """Return a replacement JSON object. Never mutate the SQLAlchemy checkpoint in place."""
    if not report.group:
        return checkpoint
    part, total = report.part, report.total
    if not 1 <= part <= MAX_PARTS or not 0 <= total <= MAX_PARTS or (total and part > total):
        raise ReadIssue("daily_format")
    groups = dict(checkpoint.get("daily_progress", {}))
    old = groups.get(report.group)
    if old is None:
        if len(groups) >= MAX_GROUPS:
            # A completed day is replaceable. Never silently discard an outstanding gap.
            closed = [key for key, row in groups.items() if not _incomplete(row)]
            if not closed:
                raise ReadIssue("scan_limit")
            del groups[min(closed, key=lambda key: groups[key]["day"])]
        old = {"day": day, "parts": "0", "total": 0, "conflict": False}
    if old["day"] != day:
        raise ReadIssue("daily_format")
    # A 10,000-part group needs at most 2,500 characters on disk regardless of arrival order.
    bits = int(old["parts"], 16) | (1 << (part - 1))
    expected = old["total"] or total
    groups[report.group] = {
        "day": day,
        "total": expected,
        "parts": format(bits, "x"),
        "received": bits.bit_count(),
        "conflict": bool(
            old["conflict"]
            or (total and expected != total)
            or (expected and bits.bit_length() > expected)
        ),
    }
    return {**checkpoint, "daily_progress": groups}
