"""Partition by exact model variant. Source roles are fixed; loose mentions stay leads."""

from itertools import batched, count

from sqlalchemy import LargeBinary, and_, bindparam, case, cast, func, or_, select

from app.core.errors import AppError
from app.models.insights import Article, ArticleOrigin, Bookmark, NewsChange
from app.models.library import Entry, Origin, Source, Suppression, uid
from app.repositories.audit import log
from app.repositories.owned import owned
from app.schemas.insights import Evidence, Facts, NewsPage, TopicView
from app.services import preferences
from app.services.daily_evidence import EXACT, exact_key, legacy_key
from app.tools import daily
from app.tools.documents import private_text
from app.tools.news_versions import MODEL, conflicts, normalize_topic, topics

PAGE = 8
PER_GROUP = 16
# A database work unit, independent of the number of items in a daily report.
_CHUNK = 200
_read_tickets = count()
ROLES = {
    "official": "announcement",
    "independent": "benchmark",
    "community": "feedback",
    "practice": "practice",
}
LABELS = {
    "announcement": "官方发布",
    "benchmark": "第三方实测",
    "feedback": "个别反馈",
    "practice": "产品实践",
    "lead": "待核对线索",
}


def source_fields(item):
    return (item.title, item.excerpt, *item.facts.values())


def classify(item):
    if item.channel == "practice":
        return "practice", ""
    fields = source_fields(item)
    candidates = topics("。".join(fields))
    if len(candidates) != 1:
        return "lead", ""
    topic = candidates.pop()
    if conflicts(topic, fields, benchmark=item.channel == "independent"):
        return "lead", ""
    if not item.url:
        return "lead", topic
    return ROLES.get(item.channel, "lead"), topic


def attribution(article):
    """A historical label is not evidence. Never mutate the stored review on read."""
    if article.kind == "benchmark" and (
        not article.topic or conflicts(article.topic, source_fields(article), benchmark=True)
    ):
        return "lead", ""
    return article.kind, article.topic


def local_copy(article, topic):
    """Review facts supersede both original display strings, never the source record."""
    if article.reviewed and topic and article.facts.get("result"):
        return topic, article.facts["result"]
    return article.title, article.excerpt


def local_columns():
    """SQL equivalent of local_copy for search and preference ordering."""
    result = func.json_extract(Article.facts, "$.result")

    def current(original, reviewed):
        return case(
            (Article.reviewed.is_(False), original),
            ((topic_clause() == Article.topic) & (result != ""), reviewed),
            else_=original,
        )

    return current(Article.title, Article.topic), current(Article.excerpt, result)


def _delivery(owner, entry_id, content):
    return select(Origin.id).where(
        Origin.owner_id == owner,
        Origin.entry_id == entry_id,
        Origin.kind == "grok_daily",
        Origin.digest == content,
    )


def _visible(owner):
    # A later receipt must not resurrect a corrected or withdrawn edition.
    seen = (
        select(NewsChange.id)
        .where(NewsChange.owner_id == owner, NewsChange.fingerprint == Article.fingerprint)
        .correlate(Article)
    )
    allowed = seen.where(
        NewsChange.current.is_(True),
        NewsChange.article_id == Article.id,
        NewsChange.article_version == Article.version,
        NewsChange.origin_id == ArticleOrigin.id,
        NewsChange.visible.is_(True),
        _delivery(owner, Entry.id, Entry.digest)
        .join(Source, Origin.source_id == Source.id)
        .where(
            Origin.id == NewsChange.receipt_id,
            Source.id == NewsChange.source_id,
            Source.owner_id == owner,
            Source.kind == "grok_daily",
        )
        .correlate(Entry, NewsChange)
        .exists(),
    ).correlate(Article, ArticleOrigin, Entry)
    return or_(~seen.exists(), allowed.exists())


def _receipt_conditions(owner, *, verify=False, include_history=False):
    """An old current link may point at a projection of the owner's private rewrite."""
    edited = func.json_extract(Entry.edits, "$.body")
    delivery = _delivery(owner, Entry.id, Entry.digest).exists()
    if not verify:
        # A standalone projection can be read locally. Once collection traces
        # exist, a matching manual upload cannot substitute for the daily.
        tracked = select(Origin.id).where(Origin.owner_id == owner, Origin.entry_id == Entry.id)
        delivery = or_(delivery, ~tracked.exists())
    return and_(
        Article.owner_id == owner,
        ArticleOrigin.owner_id == owner,
        Entry.owner_id == owner,
        ArticleOrigin.current.is_(True),
        or_(edited.is_(None), edited == Entry.body),
        delivery,
        True if include_history else _visible(owner),
    )


def _receipt_value(*, verify=False, sequence=False):
    fields = (
        Entry.published_at,
        ArticleOrigin.created_at,
        Article.fingerprint,
        Article.title,
        Article.excerpt,
        Article.url,
        Article.channel,
    )
    raw = cast(Entry.body, LargeBinary)
    if verify:
        return func.daily_support(Entry.owner_id, raw, *fields)
    # COALESCE fetches the large text only when it wasn't checked in this
    # execution. The anonymous bind is evaluated once per statement run.
    ticket = bindparam(None, callable_=_read_tickets.__next__)
    args = (ticket, Entry.id, Entry.owner_id, *fields)
    read = func.daily_sequence if sequence else func.daily_read
    return func.coalesce(read(*args), read(*args, raw))


def public_origin(owner, *, verify=False, include_history=False):
    return and_(
        _receipt_conditions(owner, verify=verify, include_history=include_history),
        _receipt_value(verify=verify),
    )


def public_position(owner, before):
    """Tie-break only. The active-article check still controls visibility."""
    latest = (
        select(_receipt_value(sequence=True))
        .select_from(ArticleOrigin)
        .join(Entry, Entry.id == ArticleOrigin.entry_id)
        .where(
            ArticleOrigin.article_id == Article.id,
            ArticleOrigin.created_at < before,
            _receipt_conditions(owner),
        )
        .order_by(ArticleOrigin.created_at.desc(), Entry.id.desc())
        .limit(1)
        .correlate(Article)
        .scalar_subquery()
    )
    return func.coalesce(latest, "") + "article:" + Article.id


def active_article(owner, *, before=None, include_history=False):
    origin = (
        select(ArticleOrigin.id)
        .join(Entry, Entry.id == ArticleOrigin.entry_id)
        .where(
            ArticleOrigin.article_id == Article.id,
            public_origin(owner, include_history=include_history),
        )
    )
    if before is not None:
        origin = origin.where(ArticleOrigin.created_at < before)
    return origin.exists()


def retire_unproven(db, owner, entry_id):
    """Close unsupported links before new evidence could make them look continuous."""
    query = (
        select(ArticleOrigin)
        .join(Entry, Entry.id == ArticleOrigin.entry_id)
        .join(Article, Article.id == ArticleOrigin.article_id)
        .where(
            ArticleOrigin.owner_id == owner,
            ArticleOrigin.entry_id == entry_id,
            ArticleOrigin.current.is_(True),
            public_origin(owner, include_history=True).is_not(True),
        )
    )
    _retire(db, owner, query, set())


def detach(db, owner, entry_id, keep=None):
    """Updates retire the prior projection. Only deliberate deletion may erase personal notes."""

    query = select(ArticleOrigin).where(
        ArticleOrigin.owner_id == owner, ArticleOrigin.entry_id == entry_id
    )
    if keep is not None:
        query = query.where(ArticleOrigin.current.is_(True))
    _retire(db, owner, query, keep)


def _retire(db, owner, query, keep):
    # Seek on the unique (owner, entry, article) index. Updating/deleting a batch
    # changes the result set, so advancing by an offset could skip the next batch.
    query = query.order_by(ArticleOrigin.article_id).limit(_CHUNK)
    cursor = ""
    while refs := list(db.scalars(query.where(ArticleOrigin.article_id > cursor))):
        cursor = refs[-1].article_id
        stale = []
        for ref in refs:
            if keep is None:
                db.delete(ref)
            elif ref.article_id not in keep:
                ref.current = False
            else:
                continue
            stale.append(ref.article_id)
        if not stale:
            continue
        db.flush()
        any_origin = (
            select(ArticleOrigin.id)
            .where(ArticleOrigin.owner_id == owner, ArticleOrigin.article_id == Article.id)
            .exists()
        )
        rows = db.execute(
            select(Article, any_origin).where(
                Article.owner_id == owner,
                Article.id.in_(stale),
                ~active_article(owner, include_history=True),
            )
        )
        for row, has_source in rows:
            if has_source:
                row.version += 1
            else:
                db.delete(row)
        db.flush()


def story_key(item):
    key = legacy_key(item)
    if isinstance(item, Article) and not item.fingerprint.startswith(EXACT):
        return key
    return exact_key(key, item.title, item.excerpt)


def supports_excerpt(db, owner, article):
    """Before a public excerpt leaves the library, check a selected delivery in full."""
    return db.scalar(
        select(ArticleOrigin.id)
        .select_from(ArticleOrigin)
        .join(Entry, Entry.id == ArticleOrigin.entry_id)
        .join(Article, Article.id == ArticleOrigin.article_id)
        .where(Article.id == article.id, public_origin(owner, verify=True))
        .limit(1)
    )


def _reconcile_chunk(db, owner, entry_id, items, now):
    candidates, keys = [], set()
    for item in items:
        folded = legacy_key(item)
        key = exact_key(folded, item.title, item.excerpt)
        removals = {key, folded}
        for previous in item.prior_versions():
            old = legacy_key(previous)
            removals.update((old, exact_key(old, previous.title, previous.excerpt)))
        keys.update(removals)
        candidates.append((item, key, folded, removals))
    blocked = set(
        db.scalars(
            select(Suppression.fingerprint).where(
                Suppression.owner_id == owner, Suppression.fingerprint.in_(keys)
            )
        )
    )
    # Test each block before deduplicating: a separate, unaltered rendering
    # of the same words need not share an old anchor's removal.
    incoming, legacy, uncertain = {}, {}, set()
    for item, key, folded, removals in candidates:
        if key in blocked or folded in blocked:
            continue
        if removals.isdisjoint(blocked):
            uncertain.discard(key)
        elif key not in incoming:
            uncertain.add(key)
        incoming.setdefault(key, item)
        legacy[key] = folded
    if uncertain:
        # A removed positive may have been a separate story. Keep a distinct
        # exact rendering already retained for this delivery, never recreate
        # a deleted one just because the parser now sees its hidden words.
        retained = db.execute(
            select(Article.fingerprint, Article.title, Article.excerpt)
            .join(ArticleOrigin, ArticleOrigin.article_id == Article.id)
            .where(
                Article.owner_id == owner,
                ArticleOrigin.owner_id == owner,
                ArticleOrigin.entry_id == entry_id,
                Article.fingerprint.in_(uncertain | {legacy[k] for k in uncertain}),
            )
        )
        uncertain.difference_update(exact_key(*row) for row in retained)
        for key in uncertain:
            incoming.pop(key)
            legacy.pop(key)
    if not incoming:
        return set()
    current = (
        select(ArticleOrigin.id)
        .where(
            ArticleOrigin.owner_id == owner,
            ArticleOrigin.article_id == Article.id,
            ArticleOrigin.current.is_(True),
        )
        .exists()
    )
    existing = {
        article.fingerprint: (article, active, linked)
        for article, active, linked in db.execute(
            select(Article, active_article(owner, include_history=True), current).where(
                Article.owner_id == owner,
                Article.fingerprint.in_(incoming.keys() | set(legacy.values())),
            )
        )
    }
    rows = {}
    for key, item in incoming.items():
        match = existing.get(key) or existing.get(legacy[key])
        if not match:
            continue
        article, active, linked = match
        if article.title != item.title or article.excerpt != item.excerpt:
            continue
        # A later independent source may support the same text. Don't let that
        # retroactively validate a preview or issue made from a private edit.
        if linked and not active:
            article.version += 1
        if article.version > 1 and not active:
            article.updated_at = now
        rows[key] = article
    origins = {}
    if rows:
        ids = [row.id for row in rows.values()]
        origins = {
            ref.article_id: ref
            for ref in db.scalars(
                select(ArticleOrigin).where(
                    ArticleOrigin.owner_id == owner,
                    ArticleOrigin.entry_id == entry_id,
                    ArticleOrigin.article_id.in_(ids),
                )
            )
        }
    for key, item in incoming.items():
        if key not in rows:
            kind, topic = classify(item)
            rows[key] = Article(
                id=uid(),
                owner_id=owner,
                created_at=now,
                updated_at=now,
                channel=item.channel,
                fingerprint=key,
                title=item.title,
                url=item.url,
                excerpt=item.excerpt,
                published_at=item.published_at,
                kind=kind,
                topic=topic,
                facts=item.facts,
                stated_date=item.stated_date,
                stated_time=item.stated_time,
            )
            db.add(rows[key])
    # Flush parents before children, and children before processing the next
    # chunk. No commit here: the source checkpoint shares this transaction.
    db.flush()
    for row in rows.values():
        if origin := origins.get(row.id):
            if not origin.current:
                origin.current = True
                origin.created_at = max(origin.created_at, now)
        else:
            db.add(
                ArticleOrigin(
                    id=uid(), owner_id=owner, article_id=row.id, entry_id=entry_id, created_at=now
                )
            )
    db.flush()
    return {row.id for row in rows.values()}


def reconcile(db, owner, entry, body, now):
    if entry.owner_id != owner:
        raise AppError("not_found", "找不到这条记录。", 404)
    keep = set()
    # Personal text stays in the library and its editions, never a public feed.
    if "body" not in entry.edits or (
        entry.edits["body"] == entry.body and db.scalar(_delivery(owner, entry.id, entry.digest))
    ):
        for chunk in batched(daily.projection_parts(body, entry.published_at, now), _CHUNK):
            keep.update(_reconcile_chunk(db, owner, entry.id, chunk, now))
    detach(db, owner, entry.id, keep)
    return len(keep)


def source_labels(db, owner, rows, at=None):
    # Reuse the exact original check once per slice. A channel label
    # cannot authorize a read or substitute for a missing receipt.
    from app.services import daily_original

    return daily_original.attributed(db, owner, rows, at)[1] if rows else {}


def evidence(article, saved=None, db=None, *, source=None):
    kind, topic = attribution(article)
    title, excerpt = local_copy(article, topic)
    eligible = public_origin(article.owner_id).label("eligible")
    refs = (
        []
        if db is None
        else list(
            db.execute(
                select(ArticleOrigin.entry_id, eligible)
                .join(Entry, Entry.id == ArticleOrigin.entry_id)
                .join(Article, Article.id == ArticleOrigin.article_id)
                .where(
                    ArticleOrigin.owner_id == article.owner_id,
                    Entry.owner_id == article.owner_id,
                    ArticleOrigin.article_id == article.id,
                )
                .order_by(eligible.desc(), ArticleOrigin.created_at.desc())
                .limit(10)
            )
        )
    )
    archived = bool(refs and not refs[0][1])
    origins = [k for k, current in refs if archived or current]
    if origins and not archived and source is None:
        source = source_labels(db, article.owner_id, [article])[article.id]
    return Evidence(
        archived=archived,
        id=article.id,
        version=article.version,
        source="旧版日报 · 仅供回查" if archived else source or daily.DEFAULT_TITLE,
        channel=article.channel,
        kind=kind,
        topic=topic,
        title=title,
        url=article.url,
        excerpt=excerpt,
        facts=Facts.model_validate(article.facts),
        reviewed=article.reviewed,
        published_at=article.published_at,
        received_at=article.created_at,
        stated_date=article.stated_date,
        stated_time=article.stated_time,
        origin_ids=origins,
        saved_version=saved.version if saved else 0,
        project_id=saved.project_id if saved else None,
    )


def review(db, owner, key, data, now):
    row = owned(db, Article, owner, key, data.version)
    if not db.scalar(select(Article.id).where(Article.id == row.id, active_article(owner))):
        raise AppError("archived", "原日报已修订，请核对最新资讯。", 409)
    if data.kind != ROLES.get(row.channel) or not row.url:
        raise AppError("wrong_role", "缺少原文或证据类型不同，请先核对日报。", 422)
    if private_text(data.topic) or any(private_text(v) for v in data.facts.model_dump().values()):
        raise AppError("sensitive", "不应记录凭据。", 422)
    topic = normalize_topic(data.topic)
    known = topics(topic)
    original = source_fields(row)
    mentions = topics("。".join(original))
    if len(known) > 1 or len(mentions) > 1:
        raise AppError("mixed_version", "每条证据只核对一个版本。", 422)
    if known:
        topic = known.pop()
    if row.topic and topic != row.topic or mentions and topic not in mentions:
        raise AppError("wrong_version", "与原文标注的版本不符，请复查。", 409)
    supplied = (data.topic, *data.facts.model_dump().values())
    if any(
        conflicts(topic, fields, benchmark=data.kind == "benchmark") for fields in (original, supplied)
    ):
        raise AppError("mixed_version", "请勿把其他版本的评测写入当前记录。", 422)
    row.topic = topic
    row.kind = data.kind
    row.facts = data.facts.model_dump(exclude_defaults=True)
    row.reviewed = True
    row.version += 1
    row.updated_at = now
    log(db, owner, "public", "reviewed", key)
    return evidence(
        row,
        db.scalar(select(Bookmark).where(Bookmark.owner_id == owner, Bookmark.article_id == key)),
        db,
    )


def remove(db, owner, key, data):
    row = owned(db, Article, owner, key, data.version)
    # Even an older row still has the spelling the owner chose to remove.
    fingerprint = exact_key(row.fingerprint, row.title, row.excerpt)
    db.add(Suppression(owner_id=owner, fingerprint=fingerprint))
    db.delete(row)
    log(db, owner, "public", "removed", key)


def guidance(topic, rows):
    if rows[0].kind == "practice":
        return [], "读原文，确认场景与步骤后，可整理为自己的方法。", [rows[0].id]
    if not topic:
        return ["缺少唯一可核对的模型版本"], "先核对原文，暂不用于版本比较。", []
    by_kind = {}
    for row in rows:
        by_kind.setdefault(row.kind, row)
    gaps = []
    if "announcement" not in by_kind:
        gaps.append("暂无带原文的发布公告")
    if "benchmark" not in by_kind:
        gaps.append("暂无独立评测")
    elif not all(
        getattr(by_kind["benchmark"].facts, k)
        for k in ("task", "conditions", "comparison", "result", "limitation")
    ):
        gaps.append("评测条件或局限待核对")
    if "feedback" not in by_kind:
        gaps.append("暂无社区反馈")
    if "benchmark" not in by_kind:
        suggestion = "先选一个日常任务和当前版本作对照。缺少独立实测，暂不判断是否升级。"
    else:
        task = by_kind["benchmark"].facts.task or "同一项实际任务"
        suggestion = f"用「{task}」做小范围对照，固定输入，复核质量和耗时。"
        if "feedback" in by_kind:
            suggestion += "分别复测评论中的使用场景，个别意见不能代表整体。"
        if gaps:
            suggestion += "补齐证据后再决定是否替换。"
    return gaps, suggestion, [item.id for item in rows if item.kind != "lead"]


def group_key(article):
    _, topic = attribution(article)
    return topic or "#" + article.id


def topic_clause():
    # CASE short-circuits: only stored benchmarks need compatibility checking.
    # '#' cannot occur in a review topic. Singletons use the primary key.
    single = "#" + Article.id
    conflict = func.benchmark_conflict(Article.topic, Article.title, Article.excerpt, Article.facts)
    return case(
        (Article.topic == "", single),
        (Article.kind != "benchmark", Article.topic),
        (conflict, single),
        else_=Article.topic,
    )


def group(db, owner, topic_key, offset=0):
    candidate = Article.id == topic_key[1:] if topic_key.startswith("#") else Article.topic == topic_key
    filters = (
        Article.owner_id == owner,
        candidate,
        active_article(owner),
        topic_clause() == topic_key,
    )
    rank = (
        func.row_number()
        .over(partition_by=Article.kind, order_by=(Article.published_at.desc(), Article.id))
        .label("pos")
    )
    ranked = select(Article.id, rank, func.count().over().label("total")).where(*filters).subquery()
    # Interleave evidence types so the first page cannot be crowded out by comments.
    query = (
        select(Article, Bookmark, ranked.c.total)
        .join(ranked, ranked.c.id == Article.id)
        .outerjoin(Bookmark, (Bookmark.owner_id == owner) & (Bookmark.article_id == Article.id))
        .where(Article.owner_id == owner)
        .order_by(ranked.c.pos, Article.published_at.desc(), Article.id)
    )
    rows = db.execute(query.offset(offset).limit(PER_GROUP)).all()
    if not rows:
        raise AppError("not_found", "此页没有可用资料。", 404)
    labels = source_labels(db, owner, [row for row, _, _ in rows])
    entries = [evidence(row, mark, db, source=labels[row.id]) for row, mark, _ in rows]
    first = entries[0]
    gaps, suggestion, refs = (
        guidance(first.topic, entries) if not offset else ([], "请结合首屏的各类证据判断。", [])
    )
    return TopicView(
        topic=first.topic,
        label=first.topic or first.title,
        evidence=entries,
        gaps=gaps,
        suggestion=suggestion,
        references=refs,
        total=rows[0].total,
    )


def page(db, owner, q="", offset=0, channel=None):
    terms = topics(q)
    words = q.strip().lower()
    exact = terms.pop() if len(terms) == 1 and MODEL.fullmatch(normalize_topic(q)) else None
    options = preferences.current(db, owner) if not words else None
    title, excerpt = local_columns()
    order = preferences.order(options, Article.topic, title, excerpt)
    key = (Article.topic if exact else topic_clause()).label("group_key")
    filters = [Article.owner_id == owner, active_article(owner)]
    if channel:
        filters.append(Article.channel == channel)
    if exact:
        filters.extend((Article.topic == exact, topic_clause() == exact))
    elif words:
        filters.append(
            or_(
                *(
                    func.instr(func.lower(c), words) > 0
                    for c in (
                        title,
                        Article.topic,
                        excerpt,
                        func.json_extract(Article.facts, "$.task"),
                        func.json_extract(Article.facts, "$.result"),
                    )
                )
            )
        )
    matches = select(key).where(*filters).group_by(key)
    rows = db.execute(
        matches.add_columns(func.count().over().label("total"))
        .order_by(*(func.min(field) for field in order), func.max(Article.published_at).desc(), key)
        .offset(offset)
        .limit(PAGE)
    ).all()
    total = rows[0].total if rows else 0
    if offset and not rows:
        total = db.scalar(select(func.count()).select_from(matches.subquery()))
    return NewsPage(
        groups=[group(db, owner, k) for k, _ in rows],
        total=total,
        offset=offset,
        personalized=bool(order),
    )
