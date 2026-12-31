"""Daily stories in live and published briefs. Only ordered pointers are frozen."""

from datetime import date, datetime

from sqlalchemy import func, select

from app.models.insights import Article, PressLine
from app.models.library import ProjectEvent
from app.schemas.insights import PressItem
from app.services import daily_original, methods, news, preferences
from app.services.research import SHANGHAI

PAGE = 12
# An old transport marker checked by phone_projection._news, never a
# desktop label. Preserve the allowlist before projecting the mobile feed.
_PHONE_PUBLIC = "Grok Bot 日报"


def articles(owner, start, end, options):
    ready = func.max(Article.published_at, Article.updated_at)
    return (
        select(Article.id, Article.version)
        # Apply the same receipt boundary to catch-up issues and live reads.
        .where(
            Article.owner_id == owner,
            news.active_article(owner, before=end),
            ready >= start,
            ready < end,
        )
        .order_by(
            *preferences.order(options, *news.local_columns(), Article.topic),
            Article.published_at.desc(),
            news.public_position(owner, end),
        )
    )


def near(db, owner, event_ids, at, options):
    if not event_ids:
        return set()
    today = datetime.fromtimestamp(at / 1000, SHANGHAI).date()
    threshold = preferences.horizon(options)
    events = db.scalars(
        select(ProjectEvent).where(ProjectEvent.owner_id == owner, ProjectEvent.id.in_(event_ids))
    )
    return {
        e.id
        for e in events
        if e.current.get("due") and 0 < (date.fromisoformat(e.current["due"]) - today).days <= threshold
    }


def freeze(db, owner, issue, start, events, options):
    for i, (key, version) in enumerate(db.execute(articles(owner, start, issue.cutoff, options))):
        db.add(
            PressLine(
                owner_id=owner,
                issue_id=issue.id,
                created_at=issue.created_at,
                position=i,
                kind="article",
                article_id=key,
                article_version=version,
            )
        )
    for i, key in enumerate(near(db, owner, events, issue.cutoff, options)):
        db.add(
            PressLine(
                owner_id=owner,
                issue_id=issue.id,
                created_at=issue.created_at,
                position=i,
                kind="near",
                event_id=key,
            )
        )


def advice(row, kind):
    # Static prompts from the built-in library only. Never export personal notes or search history.
    if kind == "benchmark":
        method = methods.builtins()["selection"]
    elif kind == "practice":
        candidates = methods.builtins().values()
        query = row.title + " " + row.excerpt
        method = max(candidates, key=lambda m: methods.score(query, m))
        if methods.score(query, method) == 0:
            return "", ""
    else:
        return "", ""
    return method.title, method.steps[0]


def projection(
    db,
    owner,
    start,
    end,
    issue,
    events,
    options,
    offset,
    *,
    local_review=False,
    legacy_receipts=False,
    news_refs=None,
):
    if issue is None:
        query = articles(owner, start, end, options)
        alerts = near(db, owner, events, end - 1, options)
    else:
        filters = (PressLine.owner_id == owner, PressLine.issue_id == issue.id)
        query = (
            select(PressLine.article_id, PressLine.article_version)
            .where(*filters, PressLine.kind == "article")
            .order_by(PressLine.position)
        )
        alerts = set(db.scalars(select(PressLine.event_id).where(*filters, PressLine.kind == "near")))
    total = db.scalar(select(func.count()).select_from(query.order_by(None).subquery()))
    ids = list(db.execute(query.offset(offset).limit(PAGE)))
    if news_refs is not None:
        # In-process references to these exact slots only. They are never
        # fields on a response object, including a desktop Reading.
        news_refs.extend((key, version, end - 1) for key, version in ids)
    if not ids:
        return [], total, alerts
    # An unchanged article can outlive its original daily. A later copy
    # keeps it readable today, but cannot retroactively support this issue.
    lookup = {
        row.id: (row, active)
        for row, active in db.execute(
            select(Article, news.active_article(owner, before=end)).where(
                Article.owner_id == owner, Article.id.in_([key for key, _ in ids])
            )
        )
    }
    sources = {}
    if local_review:
        versions = dict(ids)
        available = [
            row for row, active in lookup.values() if active and row.version == versions[row.id]
        ]
        _, sources = daily_original.cited(db, owner, available, end - 1)
    items = []
    for key, version in ids:
        row, active = lookup.get(key, (None, False))
        if not row:
            items.append(PressItem(state="withdrawn"))
        elif not active or row.version != version:
            items.append(PressItem(state="corrected"))
        else:
            kind, topic = news.attribution(row)
            method, step = advice(row, kind)
            title, excerpt = news.local_copy(row, topic)
            source = sources[key] if local_review else _PHONE_PUBLIC
            if row.reviewed and topic:
                # Scoped phones need the internal review flag to suppress
                # this row. It is personal metadata on the older read wire.
                if local_review or not legacy_receipts:
                    source += " · 本人核对"
                if not local_review:
                    # The pairing covers the public item, not personal review fields.
                    if topic not in news.topics(row.title + "。" + row.excerpt):
                        topic = ""
                    if legacy_receipts:
                        title = topic or "资讯"
                        excerpt = "请在电脑上核对这条资讯。"
                    else:
                        title = topic or "资讯已核对"
                        excerpt = "原摘录已更新，请在电脑查看核对结果。"
                    method, step = "", ""
            items.append(
                PressItem(
                    state="available",
                    title=title,
                    topic=topic,
                    kind=kind,
                    excerpt=excerpt,
                    source=source,
                    url=row.url,
                    published_at=row.published_at,
                    stated_date=row.stated_date,
                    stated_time=row.stated_time,
                    received_at=row.created_at,
                    late=row.published_at < start,
                    method=method,
                    step=step,
                )
            )
    return items, total, alerts
