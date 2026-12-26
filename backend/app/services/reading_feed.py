"""Continuous, owner-scoped reading over current material. No re-collection on read."""

import re
from collections import defaultdict
from datetime import datetime, time, timedelta
from hashlib import sha256

from sqlalchemy import and_, case, func, literal, literal_column, or_, select, tuple_, union_all

from app.core.errors import AppError, conflict
from app.models.insights import Article, ArticleOrigin, Bookmark
from app.models.library import Entry, Origin, Project, ProjectLink
from app.repositories.owned import owned
from app.schemas import reading_feed as spec
from app.services import library, news, organizer, provenance
from app.services.reading_time import reading_time
from app.services.research import SHANGHAI
from app.tools import daily

_SECTIONS = {
    "question": "research",
    "report": "tech",
    "competitor": "product",
    "investigation": "product",
}
_RISKS = {
    "announcement": "发布方自述，尚需独立核实。",
    "benchmark": "实测结果仅适用于记录中的条件。",
    "practice": "实践方法，使用前请检查适用条件。",
    "feedback": "个别使用反馈，不代表普遍效果。",
    "lead": "待核实线索，暂不作为结论。",
}
_TOKEN = re.compile(r"([0-9]{1,15})\.([0-9]{1,18})\.([0-9]{1,18})\.([a-f0-9]{24})")
_POSITION = re.compile(r"([0-9]{1,15})\.((?:article|entry):[a-f0-9]{32})")


def _not_found():
    return AppError("not_found", "这篇资料不在当前阅读范围内。", 404)


def _invalid():
    return AppError("invalid_cursor", "阅读范围或位置无效，请回到列表刷新。", 422)


def _watermark(db, model, owner):
    rid = literal_column(model.__tablename__ + ".rowid")
    return db.scalar(select(func.max(rid)).where(model.owner_id == owner)) or 0


def _day_start(d):
    return int(datetime.combine(d, time.min, SHANGHAI).timestamp() * 1000)


def _query(db, owner, data, now, *, keys=None):
    """Freeze arrival bounds, not ownership or current edition checks."""
    today = daily.local(now).date()
    if data.day and (data.day.year < 1970 or data.day > today):
        raise AppError("invalid_day", "请选择已有资料的日期。", 422)
    if data.project_id:
        owned(db, Project, owner, data.project_id)
    scope = sha256(
        f"feed.v1\0{owner}\0{data.section}\0{data.project_id}\0{data.day}\0{data.q}".encode()
    ).hexdigest()[:24]
    cursor = getattr(data, "cursor", None)
    snapshot = data.snapshot
    after = None
    if cursor:
        mark, _, loc = cursor.partition(":")
        pos = _POSITION.fullmatch(loc)
        if not pos or snapshot and mark != snapshot:
            raise _invalid()
        snapshot = mark
        after = (int(pos[1]), pos[2])
    if snapshot:
        match = _TOKEN.fullmatch(snapshot)
        if not match or match[4] != scope or int(match[1]) > now:
            raise _invalid()
        at, entry_limit, article_limit = map(int, match.groups()[:3])
    else:
        at = now
        entry_limit = _watermark(db, Entry, owner)
        article_limit = _watermark(db, Article, owner)
        snapshot = f"{at}.{entry_limit}.{article_limit}.{scope}"
    if after and after[0] > at:
        raise _invalid()
    pieces = []
    for model, prefix, watermark in [
        (Article, "article:", article_limit),
        (Entry, "entry:", entry_limit),
    ]:
        if keys is not None and not any(key.startswith(prefix) for key in keys):
            continue
        rid = literal_column(model.__tablename__ + ".rowid")
        filters = [
            model.owner_id == owner,
            rid <= watermark,
            model.created_at <= at,
            model.published_at <= at,
        ]
        if keys is not None:
            filters.append(model.id.in_([k[len(prefix) :] for k in keys if k.startswith(prefix)]))
        if data.day:
            filters.extend(
                [
                    model.published_at >= _day_start(data.day),
                    model.published_at < _day_start(data.day + timedelta(days=1)),
                ]
            )
        if model is Article:
            if data.section == "research":
                continue
            # Reuse current publication/withdrawal rules. Do not expose the enclosing digest.
            filters.append(news.active_article(owner, before=at + 1))
            section = case(
                (Article.kind == "practice", "product"),
                (and_(Article.kind == "benchmark", news.topic_clause() == Article.topic), "tech"),
                else_="news",
            )
            title = Article.title
            current_title, body = news.local_columns()
            fields = (title, current_title, body, Article.topic)
            meta_values = Article.facts
            if data.project_id:
                filters.append(
                    select(Bookmark.id)
                    .where(
                        Bookmark.owner_id == owner,
                        Bookmark.article_id == Article.id,
                        Bookmark.project_id == data.project_id,
                    )
                    .exists()
                )
        else:
            if data.section == "news":
                continue
            trace = select(Origin.id).where(
                Origin.owner_id == owner, Origin.entry_id == Entry.id, Origin.kind == "grok_daily"
            )
            wrapper = select(ArticleOrigin.id).where(
                ArticleOrigin.owner_id == owner, ArticleOrigin.entry_id == Entry.id
            )
            filters.extend([~trace.exists(), ~wrapper.exists()])
            category = func.coalesce(func.json_extract(Entry.edits, "$.category"), Entry.category)
            section = case(_SECTIONS, value=category, else_="tech")
            title = func.coalesce(func.json_extract(Entry.edits, "$.title"), Entry.title)
            tags = func.coalesce(func.json_extract(Entry.edits, "$.tags"), Entry.tags)
            fields = (title, library.effective_body())
            meta_values = tags
            if data.project_id:
                filters.append(
                    select(ProjectLink.id)
                    .where(
                        ProjectLink.owner_id == owner,
                        ProjectLink.entry_id == Entry.id,
                        ProjectLink.project_id == data.project_id,
                    )
                    .exists()
                )
        if data.section != "all":
            filters.append(section == data.section)
        if data.q:
            values = func.json_each(meta_values).table_valued("value")
            match = (
                select(1)
                .select_from(values)
                .where(values.c.value.icontains(data.q, autoescape=True))
                .exists()
            )
            filters.append(or_(match, *(field.icontains(data.q, autoescape=True) for field in fields)))
        pieces.append(
            select(
                model.published_at.label("at"),
                (literal(prefix) + model.id).label("key"),
                model.version.label("version"),
                section.label("section"),
                title.label("title"),
            ).where(*filters)
        )
    if not pieces:
        raise _not_found()
    return union_all(*pieces).subquery(), dict(snapshot=snapshot, today=today), after


def _window(db, src, limit, position=None, *, newer=False, inclusive=False):
    stmt = select(src)
    at, key = src.c.at, src.c.key
    if position:
        point = tuple_(at, key)
        bound = point > position if newer else point <= position if inclusive else point < position
        stmt = stmt.where(bound)
    order = (at.asc(), key.asc()) if newer else (at.desc(), key.desc())
    return db.execute(stmt.order_by(*order).limit(limit)).all()


def _position(db, owner, data, now, key):
    source, _, _ = _query(db, owner, data, now, keys=[key])
    row = db.execute(select(source)).one_or_none()
    if not row:
        raise _not_found()
    return row


def _load(db, owner, rows):
    """Only the visible slice may materialize source bodies and matching AI notes."""
    articles = [r.key[8:] for r in rows if r.key.startswith("article:")]
    entries = [r.key[6:] for r in rows if r.key.startswith("entry:")]
    objects = {}
    notes = {}
    projects = defaultdict(list)
    sources = defaultdict(list)
    saved = {}
    for model, ids, prefix in [(Article, articles, "article:"), (Entry, entries, "entry:")]:
        if not ids:
            continue
        records = {
            r.id: r for r in db.scalars(select(model).where(model.owner_id == owner, model.id.in_(ids)))
        }
        objects.update((prefix + k, v) for k, v in records.items())
        notes.update((prefix + k, v) for k, v in organizer.current_notes(db, owner, records).items())
    if entries:
        for key, pid in db.execute(
            select(ProjectLink.entry_id, ProjectLink.project_id)
            .join(Project, Project.id == ProjectLink.project_id)
            .where(
                ProjectLink.owner_id == owner,
                Project.owner_id == owner,
                ProjectLink.entry_id.in_(entries),
            )
            .order_by(ProjectLink.project_id)
        ):
            projects[key].append(pid)
        for key, kind in db.execute(
            select(Origin.entry_id, Origin.kind)
            .where(Origin.owner_id == owner, Origin.entry_id.in_(entries))
            .distinct()
            .order_by(Origin.kind)
        ):
            sources[key].append(kind)
    if articles:
        saved = {
            b.article_id: b
            for b in db.scalars(
                select(Bookmark).where(Bookmark.owner_id == owner, Bookmark.article_id.in_(articles))
            )
        }
        project_ids = {b.project_id for b in saved.values() if b.project_id}
        active = set(
            db.scalars(select(Project.id).where(Project.owner_id == owner, Project.id.in_(project_ids)))
        )
        for uid, b in saved.items():
            if b.project_id in active:
                projects["article:" + uid].append(b.project_id)
    return objects, notes, projects, sources, saved


def _card(row, loaded, today, following):
    objects, notes, projects, sources, saved = loaded
    raw = objects[row.key]
    note, model = notes.get(row.key, (None, ""))
    if isinstance(raw, Article):
        stated = raw.stated_date
        timed = stated and raw.stated_time
        basis = "original" if stated else "daily"
        kind, topic = news.attribution(raw)
        _, body = news.local_copy(raw, topic)
        tags = []
        risk = raw.facts.get("limitation") or _RISKS[kind]
        if kind in ("lead", "feedback") and risk != _RISKS[kind]:
            risk = _RISKS[kind] + risk
        source = "Grok Bot 日报 · " + news.LABELS[kind]
        missing = ""
        links = projects[row.key]
        favorite = raw.id in saved
        corrected = raw.reviewed
        if note and note.lens != kind:
            note = None
    else:
        stated = timed = False
        basis = "record"
        data = library.effective(raw)
        body = data["body"]
        missing = (raw.missing or "no_answer") if not body.strip() else ""
        topic = ""
        tags = data["tags"]
        source = "、".join(sources[raw.id]) or "本机资料"
        links = projects[raw.id]
        favorite = raw.favorite
        corrected = bool(raw.edits)
        risk = "此条尚无可用回答。" if missing else "正文包含本人修订。" if "body" in raw.edits else ""
        if note and (missing or note.lens != "research" or row.section != "research"):
            note = None
    day = daily.local(row.at).date()
    closing = not following or daily.local(following.at).date() != day
    return spec.FeedItem(
        key=row.key,
        id=raw.id,
        version=row.version,
        section=row.section,
        title=row.title,
        summary=note.summary if note else library.excerpt(body, ""),
        model=model if note else "",
        summary_kind="ai" if note else "missing" if missing else "excerpt",
        published_at=row.at,
        stated_date=stated,
        stated_time=timed,
        time_info=reading_time(row.at, today, basis=basis, stated_time=timed),
        day=day,
        day_end=closing,
        today_end=closing and today == day,
        source=source,
        risk=risk,
        missing=missing,
        topic=topic,
        tags=tags,
        project_ids=links,
        favorite=favorite,
        corrected=corrected,
    )


def page(db, owner, data, now):
    src, meta, pos = _query(db, owner, data, now)
    if data.anchor:
        pivot = _position(
            db, owner, data.model_copy(update={"snapshot": meta["snapshot"]}), now, data.anchor
        )
        pos = pivot.at, pivot.key
    window = _window(db, src, data.limit + 1, pos, inclusive=bool(data.anchor))
    visible = window[: data.limit]
    loaded = _load(db, owner, visible)
    items = [
        _card(r, loaded, meta["today"], window[i + 1] if i + 1 < len(window) else None)
        for i, r in enumerate(visible)
    ]
    after = None
    if len(window) > data.limit:
        last = visible[-1]
        after = f"{meta['snapshot']}:{last.at}.{last.key}"
    return spec.FeedPage(**meta, items=items, next_cursor=after)


def _link(rows):
    if not rows:
        return None
    row = rows[0]
    return spec.FeedLink(key=row.key, title=row.title, version=row.version)


def detail(db, owner, data, now):
    src, meta, _ = _query(db, owner, data, now)
    row = _position(db, owner, data, now, data.key)
    if data.version and data.version != row.version:
        raise conflict()
    if data.anchor and data.anchor != row.key:
        _position(db, owner, data, now, data.anchor)
    loaded = _load(db, owner, [row])
    point = (row.at, row.key)
    prev = _window(db, src, 1, point, newer=True)
    nxt = _window(db, src, 1, point)
    item = _card(row, loaded, meta["today"], nxt[0] if nxt else None)
    raw = loaded[0][row.key]
    entry = article = None
    url = ""
    if isinstance(raw, Article):
        article = news.evidence(raw, loaded[-1].get(raw.id), db)
        if article.archived or not article.origin_ids:
            raise _not_found()
        body = article.excerpt
        kind = "review" if raw.reviewed else "excerpt"
        url = daily.public_link(raw.url)
        article.url = url
        article.project_id = item.project_ids[0] if item.project_ids else None
    else:
        entry = provenance.evidence(db, owner, raw.id, version=raw.version)
        body = library.effective(raw)["body"]
        kind = entry.body.kind
    return spec.FeedDetail(
        **meta,
        item=item,
        body=body,
        body_kind=kind,
        original_title=raw.title,
        url=url,
        previous=_link(prev),
        next=_link(nxt),
        return_key=data.anchor or data.key,
        entry_evidence=entry,
        article_evidence=article,
    )


def current_many(db, owner, keys, now):
    """A history page has its own chronology, so it carries no feed boundaries."""
    unique = set(keys)
    if not unique:
        return {}
    if len(unique) > 50:
        raise _invalid()
    unique = {k for k in unique if re.fullmatch(r"(?:entry|article):[a-f0-9]{32}", k)}
    if not unique:
        return {}
    src, meta, _ = _query(db, owner, spec.Scope(), now, keys=unique)
    rows = db.execute(select(src)).all()
    loaded = _load(db, owner, rows)
    return {r.key: _card(r, loaded, meta["today"], r) for r in rows}


def current(db, owner, key, now):
    return current_many(db, owner, [key], now).get(key)


def days(db, owner, data, now):
    src, meta, _ = _query(db, owner, data, now)
    stmt = select(src.c.at)
    if data.before:
        if data.before.year < 1970:
            raise _invalid()
        stmt = stmt.where(src.c.at < _day_start(data.before))
    groups = []
    after = None
    for at in db.scalars(stmt.order_by(src.c.at.desc()).execution_options(yield_per=128)):
        day = daily.local(at).date()
        if not groups or groups[-1].day != day:
            if len(groups) == data.limit:
                after = groups[-1].day
                break
            groups.append(spec.Count(day=day, count=0))
        groups[-1].count += 1
    return spec.Calendar(**meta, days=groups, next_before=after)
