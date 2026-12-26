"""Confirmed local revisions. A missing head never causes a fallback to a predecessor."""

import re
from urllib.parse import urlsplit

from sqlalchemy import func, select, tuple_
from sqlalchemy.orm import aliased

from app.core.errors import AppError, conflict
from app.models.insights import Article, ArticleOrigin, NewsChange
from app.models.library import Entry, Origin, Source
from app.repositories.audit import log
from app.repositories.owned import owned, writing
from app.schemas import news_changes as spec
from app.schemas.insights import Facts
from app.services import news
from app.services.phones import snapshot
from app.services.research import INJECTION, digest, normalized
from app.services.topic_frontier import _UNVERIFIED
from app.tools.daily import public_link
from app.tools.documents import private_text
from app.tools.news_versions import normalize_topic, topics

_CHANNELS = {
    "announcement": "official",
    "vendor_test": "official",
    "independent_test": "independent",
    "feedback": "community",
}
_COPY = re.compile(
    r"转述|转载|转发|援引|引用自|据.{1,12}报道|厂商自测|厂商公布|官方自测|已撤回|已撤稿|repost|retract",
    re.I,
)


def _require(test, code="invalid_change", status=409):
    if not test:
        raise AppError(code, "请核对资讯原文、来源、技术版本和修订顺序。", status)


def _topic(value):
    topic = normalize_topic(value)
    found = topics(topic)
    _require(
        not private_text(topic)
        and len(found) <= 1
        and re.search(r"[a-zA-Z一-龥]", topic)
        and re.search(r"\d", topic),
        "invalid_topic",
        422,
    )
    if found:
        exact = found.pop()
        _require(
            normalized(exact).replace(" ", "-") == normalized(topic).replace(" ", "-"),
            "invalid_topic",
            422,
        )
        return exact
    return topic


def _receipts(owner, pins=None):
    # A matching manual upload or another owner's registration is never a daily receipt.
    link = aliased(Origin)
    pinned = () if pins is None else (tuple_(ArticleOrigin.id, link.id).in_(pins),)
    return (
        select(Article, ArticleOrigin, link)
        .select_from(Article)
        .join(ArticleOrigin, ArticleOrigin.article_id == Article.id)
        .join(Entry, Entry.id == ArticleOrigin.entry_id)
        .join(link, link.entry_id == Entry.id)
        .join(Source, Source.id == link.source_id)
        .where(
            *pinned,
            news.public_origin(owner, verify=True, include_history=True),
            link.owner_id == owner,
            link.kind == "grok_daily",
            link.digest == Entry.digest,
            Source.owner_id == owner,
            Source.kind == "grok_daily",
        )
    )


def _valid(article, topic, role):
    kind, version = news.attribution(article)
    if (
        version != topic
        or news.story_key(article) != article.fingerprint
        or not public_link(article.url)
    ):
        return False
    text = " ".join(news.source_fields(article))
    if INJECTION.search(text) or private_text(text):
        return False
    if role in ("repost", "rumor"):
        return True
    if (
        not article.reviewed
        or _CHANNELS[role] != article.channel
        or kind != news.ROLES[article.channel]
        or _UNVERIFIED.search(normalized(text))
    ):
        return False
    if role == "vendor_test":
        return bool(article.facts.get("result") and article.facts.get("task"))
    return True


def _attach(db, owner, change):
    row = owned(db, Article, owner, change.article_id, change.article_version)
    _require(_valid(row, change.topic, change.role), "unsupported_article")
    receipt = db.execute(
        _receipts(owner)
        .where(Article.id == row.id)
        .order_by(ArticleOrigin.created_at, ArticleOrigin.id, Source.id)
        .limit(1)
    ).first()
    _require(receipt, "missing_origin")
    _, origin, link = receipt
    prior = db.scalars(
        select(NewsChange.record).where(
            NewsChange.owner_id == owner, NewsChange.fingerprint == row.fingerprint
        )
    ).first()
    _require(prior is None or prior == change.record, "already_bound")
    visible = change.role not in {"repost", "rumor"}
    if change.role == "independent_test" and any(
        _COPY.search(normalized(text)) for text in news.source_fields(row)
    ):
        visible = False
    return dict(
        visible=visible,
        fingerprint=row.fingerprint,
        origin_id=origin.id,
        receipt_id=link.id,
        source_id=link.source_id,
    )


def record(factory, owner, data, now):
    fields = data.model_dump(exclude={"confirm"})
    fields["topic"] = _topic(data.topic)
    _require(
        not any(private_text(fields[k]) for k in ("record", "publisher", "study", "event")),
        "invalid_binding",
        422,
    )
    request_digest = digest(fields)
    metadata = {"visible": False}
    with writing(factory) as db:
        prev = db.scalar(
            select(NewsChange).where(
                NewsChange.owner_id == owner,
                NewsChange.record == data.record,
                NewsChange.current.is_(True),
            )
        )
        if prev:
            _require(
                all(getattr(prev, k) == fields[k] for k in spec.Identity.model_fields), "wrong_binding"
            )
            if data.revision <= prev.revision:
                saved = db.scalar(
                    select(NewsChange.request_digest).where(
                        NewsChange.owner_id == owner,
                        NewsChange.record == data.record,
                        NewsChange.revision == data.revision,
                    )
                )
                _require(saved == request_digest, "revision_conflict")
                return spec.Recorded(
                    result="late" if data.revision < prev.revision else "duplicate",
                    record=data.record,
                    revision=data.revision,
                )
        _require(data.revision == (prev.revision + 1 if prev else 1), "revision_gap")
        actions = (
            {"publish"}
            if not prev
            else ({"reopen"} if prev.action == "withdraw" else {"correct", "withdraw"})
        )
        _require(data.action in actions, "wrong_action")
        if data.action != "withdraw":
            metadata = _attach(db, owner, data.model_copy(update={"topic": fields["topic"]}))
            if data.action == "correct":
                _require(
                    prev.article_id != data.article_id or prev.article_version != data.article_version,
                    "unchanged_article",
                )
        if prev:
            prev.current = False
        db.add(
            NewsChange(
                **fields,
                **metadata,
                owner_id=owner,
                created_at=now,
                request_digest=request_digest,
                current=True,
            )
        )
        log(db, owner, "news_change", data.action, data.article_id)
        db.flush()
    return spec.Recorded(result="accepted", record=data.record, revision=data.revision)


def _entry(change, proof):
    item = spec.Entry(
        **{
            k: getattr(change, k)
            for k in ("record", "publisher", "study", "role", "revision", "action", "stance")
        },
        status="unavailable",
    )
    if change.action == "withdraw":
        item.status = "withdrawn"
        return item
    if not proof:
        return item
    row, origin, link = proof
    if (
        row.version != change.article_version
        or row.fingerprint != change.fingerprint
        or link.source_id != change.source_id
        or not _valid(row, change.topic, change.role)
    ):
        return item
    item.status = "current" if change.current else "superseded"
    item.article_id = row.id
    item.article_version = row.version
    item.receipt = origin.entry_id
    item.title = row.title
    item.quote = row.facts.get("result") or row.excerpt
    item.url = row.url
    item.facts = Facts.model_validate(row.facts)
    item.verified = change.visible
    return item


def _assess(items, partial):
    claims = set()
    groups = []
    gaps = []
    for item in items:
        if item.status != "current" or not item.verified or item.role != "independent_test":
            continue
        facts = item.facts
        if (
            not all((facts.task, facts.conditions, facts.comparison, facts.result, facts.limitation))
            or item.stance == "neutral"
        ):
            gaps.append("缺少完整实测条件、独立性或明确判断。")
            continue
        host = urlsplit(item.url).hostname
        if not host:
            continue
        claims.add(item.stance)
        # Group by connected provenance, even when a later record bridges two
        # previously disjoint clusters. Each page has at most fifty records.
        identities = {("publisher", item.publisher), ("study", item.study), ("host", host)}
        related = [group for group in groups if group[0] & identities]
        if related:
            representative = related[0][1]
            for group in related:
                identities.update(group[0])
                groups.remove(group)
        else:
            representative = item
        groups.append((identities, representative))
    for _, representative in groups:
        representative.counted = True
    if any(item.status == "current" and not item.verified for item in items):
        gaps.append("转载、撤稿标记或待核消息不算独立依据。")
    if not claims:
        gaps.append("尚无符合条件的独立实测。")
    if len(claims) > 1:
        gaps.append("同一命题有支持和反例，请核对任务与条件。")
    if partial:
        gaps.append("本页只显示部分记录，不能代替全部来源。")
    result = (
        "partial"
        if partial
        else "conflicting"
        if len(claims) > 1
        else "supported"
        if "support" in claims
        else "refuted"
        if claims
        else "unconfirmed"
    )
    return result, list(dict.fromkeys(gaps))


def _page(db, owner, data):
    topic = _topic(data.topic)
    where = [NewsChange.owner_id == owner, NewsChange.event == data.event, NewsChange.topic == topic]
    if not data.history:
        where.append(NewsChange.current.is_(True))
    total = db.scalar(select(func.count()).select_from(NewsChange).where(*where))
    changes = list(
        db.scalars(
            select(NewsChange)
            .where(*where)
            .order_by(NewsChange.created_at.desc(), NewsChange.revision.desc(), NewsChange.id)
            .offset(data.offset)
            .limit(data.limit)
        )
    )
    ids = [x.article_id for x in changes if x.article_id]
    receipts = {}
    if ids:
        pins = [(x.origin_id, x.receipt_id) for x in changes if x.article_id]
        receipts = {
            (r.id, org.id, link.id): (r, org, link)
            for r, org, link in db.execute(_receipts(owner, pins).where(Article.id.in_(ids)))
        }
    items = [_entry(c, receipts.get((c.article_id, c.origin_id, c.receipt_id))) for c in changes]
    if data.history and changes:
        next_steps = [(c.record, c.revision + 1) for c in changes]
        withdrawn = set(
            db.execute(
                select(NewsChange.record, NewsChange.revision).where(
                    NewsChange.owner_id == owner,
                    NewsChange.action == "withdraw",
                    tuple_(NewsChange.record, NewsChange.revision).in_(next_steps),
                )
            )
        )
        for item, step in zip(items, next_steps, strict=True):
            if step in withdrawn and item.status == "superseded":
                item.status = "withdrawn"
    more = data.offset + len(items) < total
    status, gaps = _assess(items, more or data.offset > 0)
    return spec.Timeline(
        event=data.event,
        topic=topic,
        history=data.history,
        total=total,
        offset=data.offset,
        more=more,
        items=items,
        independent_on_page=sum(i.counted for i in items),
        assessment=status,
        gaps=gaps,
    )


def timeline(factory, owner, data):
    with snapshot(factory) as db:
        page = _page(db, owner, data)
    with snapshot(factory) as db:
        if page != _page(db, owner, data):
            raise conflict()
    return page


def directory(factory, owner, data):
    """A historical card locates its current chain, never the historical excerpt."""
    where = [NewsChange.owner_id == owner, NewsChange.current.is_(True)]
    if data.article_id:
        previous = aliased(NewsChange)
        where.append(
            NewsChange.record.in_(
                select(previous.record).where(
                    previous.owner_id == owner, previous.article_id == data.article_id
                )
            )
        )
    with snapshot(factory) as db:
        rows = list(
            db.scalars(
                select(NewsChange)
                .where(*where)
                .order_by(NewsChange.event, NewsChange.topic, NewsChange.record)
                .offset(data.offset)
                .limit(data.limit + 1)
            )
        )
        return spec.Directory(
            items=[
                spec.Binding.model_validate(row, from_attributes=True) for row in rows[: data.limit]
            ],
            offset=data.offset,
            more=len(rows) > data.limit,
        )
