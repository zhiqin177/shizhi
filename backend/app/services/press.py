"""Daily stories in live and published briefs. Only ordered pointers are frozen."""

from datetime import date, datetime

from sqlalchemy import func, select

from app.models.insights import Article, PressLine
from app.models.library import ProjectEvent
from app.schemas.insights import PressItem
from app.services import methods, news, preferences
from app.services.research import SHANGHAI

PAGE = 12


def articles(owner, start, end, options):
    ready = func.max(Article.published_at, Article.updated_at)
    return (
        select(Article.id, Article.version)
        .where(Article.owner_id == owner, news.active_article(owner), ready >= start, ready < end)
        .order_by(
            *preferences.order(options, Article.title, Article.excerpt, Article.topic),
            Article.published_at.desc(),
            Article.id,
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


def advice(row):
    # Static prompts from the built-in library only. Never export personal notes or search history.
    if row.kind == "benchmark":
        method = methods.builtins()["selection"]
    elif row.kind == "practice":
        candidates = methods.builtins().values()
        query = row.title + " " + row.excerpt
        method = max(candidates, key=lambda m: methods.score(query, m))
        if methods.score(query, method) == 0:
            return "", ""
    else:
        return "", ""
    return method.title, method.steps[0]


def projection(db, owner, start, end, issue, events, options, offset):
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
    if not ids:
        return [], total, alerts
    lookup = {
        row.id: row
        for row in db.scalars(
            select(Article).where(Article.owner_id == owner, Article.id.in_([key for key, _ in ids]))
        )
    }
    items = []
    for key, version in ids:
        row = lookup.get(key)
        if not row:
            items.append(PressItem(state="withdrawn"))
        elif row.version != version:
            items.append(PressItem(state="corrected"))
        else:
            method, step = advice(row)
            items.append(
                PressItem(
                    state="available",
                    title=row.title,
                    topic=row.topic,
                    kind=row.kind,
                    excerpt=row.excerpt,
                    source="Grok Bot 日报",
                    url=row.url,
                    published_at=row.published_at,
                    stated_date=row.stated_date,
                    received_at=row.created_at,
                    late=row.published_at < start,
                    method=method,
                    step=step,
                )
            )
    return items, total, alerts
