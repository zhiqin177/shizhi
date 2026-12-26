"""Local links to noteworthy daily articles, scored without a project or a new collection."""

import re
from itertools import batched
from urllib.parse import urlsplit

from sqlalchemy import select

from app.models.insights import Article, ArticleOrigin
from app.models.library import Entry
from app.services import home, news, preferences, quality
from app.services.organizer import current_notes
from app.services.research import INJECTION, digest, normalized
from app.tools.daily import public_link
from app.tools.documents import private_text

# Keep an inline warning even when a delivery describes itself as an official release.
_UNVERIFIED = re.compile(
    r"网传|传闻|传言|谣言|谣传|据传|据说|听说|爆料|存疑|待核|待证实|未(?:经|获|被|得到)?(?:证实|核实|确认)"
    r"|\b(?:rumou?r(?:s|ed)?|unconfirmed|unverified|reportedly)\b"
)


def _eligible(row, now):
    if (
        row.updated_at > now
        or not public_link(row.url)
        or urlsplit(row.url).hostname == "fixture.example"
        or row.kind != news.ROLES.get(row.channel)
        or row.kind == "feedback"
    ):
        return False
    return not any(
        quality.noise(text)
        or INJECTION.search(text)
        or private_text(text)
        or _UNVERIFIED.search(normalized(text))
        for text in news.source_fields(row)
    )


def _supported(db, owner, latest, now, batch):
    # The desk also displays legacy projections. A highlight must still refer to an
    # actual delivery of this edition. Check a shortlist in bulk in the caller's snapshot.
    return set(
        db.scalars(
            select(Article.id)
            .join(ArticleOrigin, ArticleOrigin.article_id == Article.id)
            .join(Entry, Entry.id == ArticleOrigin.entry_id)
            .where(
                Article.id.in_([item.id for _, _, item in batch]),
                Entry.published_at.between(home.as_of_day(latest), latest),
                ArticleOrigin.created_at <= now,
                news.public_origin(owner, verify=True),
            )
        )
    )


def frontier(db, owner, now) -> list[dict]:
    """Return article locators only. The caller owns the read snapshot and final recheck."""
    latest, articles = home.daily_rows(db, owner, now)
    records = {row.id: row for row in articles if _eligible(row, now)}
    if not records:
        return []
    options = preferences.current(db, owner, as_of=now)
    notes = current_notes(db, owner, records)
    ranked = []
    for row in records.values():
        item = news.evidence(row)
        note, _ = notes.get(row.id, (None, ""))
        assessment = home.evaluate(item, [], options, now, note)
        if assessment.exclusion:
            continue
        key = digest(item.topic, item.kind, normalized(item.excerpt), row.facts)
        order = (
            assessment.preference != "prefer",
            -assessment.score,
            -item.published_at,
            item.title,
            item.id,
        )
        ranked.append((order, key, item))

    picks, seen = [], set()
    # Skip later copies only after an earlier copy has passed the origin check.
    candidates = (candidate for candidate in sorted(ranked) if candidate[1] not in seen)
    for batch in batched(candidates, home.POLICY.max_picks):
        valid = _supported(db, owner, latest, now, batch)
        for _, key, item in batch:
            if item.id not in valid or key in seen:
                continue
            seen.add(key)
            picks.append(
                dict(
                    id=item.id,
                    version=item.version,
                    title=item.title,
                    kind=item.kind,
                    label=news.LABELS[item.kind],
                )
            )
            if len(picks) == home.POLICY.max_picks:
                return picks
    return picks
