"""Partition by exact model variant. Source roles are fixed; loose mentions stay leads."""

import re
import unicodedata

from sqlalchemy import case, func, or_, select

from app.core.errors import AppError
from app.models.insights import Article, ArticleOrigin, Bookmark
from app.models.library import Entry, Suppression
from app.repositories.audit import log
from app.repositories.owned import owned
from app.schemas.insights import Evidence, Facts, NewsPage, TopicView
from app.services import preferences
from app.services.research import digest, normalized
from app.tools import daily
from app.tools.documents import private_text

PAGE = 8
PER_GROUP = 16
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
NAMES = {
    "gpt": "GPT",
    "deepseek": "DeepSeek",
    "gemini": "Gemini",
    "claude": "Claude",
    "qwen": "Qwen",
    "弦音": "弦音",
    "星图": "星图",
    "grok": "Grok",
    "chatgpt": "ChatGPT",
    "orca": "Orca",
    "llama": "Llama",
    "kimi": "Kimi",
    "glm": "GLM",
    "minimax": "MiniMax",
    "mistral": "Mistral",
    "豆包": "豆包",
    "通义千问": "通义千问",
    "文心": "文心",
    "seedance": "Seedance",
}
# Keep point versions, sizes, dated snapshots and release channels. A bare family never inherits a score.
MODEL = re.compile(
    r"(?<![a-z0-9])(?P<family>gpt|chatgpt|deepseek|gemini|claude|qwen|弦音|星图|grok|orca|llama|kimi|glm|minimax|mistral|豆包|通义千问|文心|seedance)[ -]*"
    r"(?P<version>(?:(?:opus|sonnet|haiku)[ -]+)?[vrkm]?\d+(?:\.\d+)*(?:[a-z](?![a-z]))?"
    r"(?:-[a-z0-9]+(?:\.[0-9]+)*| (?:pro|mini|nano|flash|lite|thinking|instant|codex|max|preview|exp|plus|turbo|sonnet|opus|haiku|instruct|chat|fast|ultra|vision|audio|realtime|beta|\d+b)(?![a-z0-9]))*)"
    r"(?![a-z0-9_-]|\.\d)",
    re.I,
)
MULTI = re.compile(
    r"(?i)(?:\bvs\.?|\bversus|\band|\bor|对比|相比|与|和|、|/|→|升到|升级到)\s*[vr]?\d+\.\d+"
)


def normalize_topic(value):
    return " ".join(unicodedata.normalize("NFKC", value).replace("‑", "-").replace("–", "-").split())


def topics(text):
    names = set()
    text = normalize_topic(text)
    for match in MODEL.finditer(text):
        family = NAMES[match["family"].casefold()]
        version = match["version"].lower().replace(" ", "-")
        if family == "DeepSeek" and version.startswith(("r", "v")):
            version = version[0].upper() + version[1:]
        names.add(f"{family}-{version}")
    return names


def classify(item):
    if item.channel == "practice":
        return "practice", ""
    text = " ".join([item.title, item.excerpt, *item.facts.values()])
    candidates = topics(text)
    if len(candidates) != 1 or MULTI.search(text):
        return "lead", ""
    topic = candidates.pop()
    if not item.url:
        return "lead", topic
    return ROLES.get(item.channel, "lead"), topic


def active_article(owner):
    return (
        select(ArticleOrigin.id)
        .where(
            ArticleOrigin.owner_id == owner,
            ArticleOrigin.article_id == Article.id,
            ArticleOrigin.current.is_(True),
        )
        .exists()
    )


def detach(db, owner, entry_id, keep=None):
    """Updates retire the prior projection. Only deliberate deletion may erase personal notes."""

    refs = list(
        db.scalars(
            select(ArticleOrigin).where(
                ArticleOrigin.owner_id == owner, ArticleOrigin.entry_id == entry_id
            )
        )
    )
    for ref in refs:
        if keep is not None:
            if ref.article_id in keep or not ref.current:
                continue
            ref.current = False
        else:
            db.delete(ref)
        db.flush()
        origins = select(ArticleOrigin.id).where(
            ArticleOrigin.owner_id == owner, ArticleOrigin.article_id == ref.article_id
        )
        if not db.scalar(origins):
            db.delete(owned(db, Article, owner, ref.article_id))
        elif not db.scalar(origins.where(ArticleOrigin.current.is_(True))):
            row = owned(db, Article, owner, ref.article_id)
            row.version += 1
    db.flush()


def reconcile(db, owner, entry, body, now):
    items = daily.parts(body, entry.published_at, now)
    keep = set()
    for item in items:
        kind, topic = classify(item)
        key = digest(
            "grok-story",
            item.channel,
            item.url,
            normalized(item.title),
            normalized(item.excerpt),
            item.facts,
            item.published_at if item.stated_date else None,
        )
        if db.scalar(
            select(Suppression.id).where(Suppression.owner_id == owner, Suppression.fingerprint == key)
        ):
            continue
        row = db.scalar(select(Article).where(Article.owner_id == owner, Article.fingerprint == key))
        if not row:
            row = Article(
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
            )
            db.add(row)
            db.flush()
        keep.add(row.id)
        origin = db.scalar(
            select(ArticleOrigin).where(
                ArticleOrigin.owner_id == owner,
                ArticleOrigin.article_id == row.id,
                ArticleOrigin.entry_id == entry.id,
            )
        )
        if not origin or not origin.current:
            if row.version > 1 and not db.scalar(
                select(Article.id).where(Article.id == row.id, active_article(owner))
            ):
                row.updated_at = now
            if origin:
                origin.current = True
            else:
                db.add(
                    ArticleOrigin(owner_id=owner, article_id=row.id, entry_id=entry.id, created_at=now)
                )
    detach(db, owner, entry.id, keep)
    return len(keep)


def evidence(article, saved=None, db=None):
    refs = (
        []
        if db is None
        else list(
            db.execute(
                select(ArticleOrigin.entry_id, ArticleOrigin.current)
                .join(Entry, Entry.id == ArticleOrigin.entry_id)
                .where(
                    ArticleOrigin.owner_id == article.owner_id,
                    Entry.owner_id == article.owner_id,
                    ArticleOrigin.article_id == article.id,
                )
                .order_by(ArticleOrigin.current.desc(), ArticleOrigin.created_at.desc())
                .limit(10)
            )
        )
    )
    archived = bool(refs and not refs[0][1])
    origins = [k for k, current in refs if archived or current]
    return Evidence(
        archived=archived,
        id=article.id,
        version=article.version,
        source="Grok Bot 日报",
        channel=article.channel,
        kind=article.kind,
        topic=article.topic,
        title=article.title,
        url=article.url,
        excerpt=article.excerpt,
        facts=Facts.model_validate(article.facts),
        reviewed=article.reviewed,
        published_at=article.published_at,
        received_at=article.created_at,
        stated_date=article.stated_date,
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
    original = " ".join([row.title, row.excerpt, *row.facts.values()])
    if len(known) > 1 or MULTI.search(topic) or len(topics(original)) > 1 or MULTI.search(original):
        raise AppError("mixed_version", "每条证据只核对一个版本。", 422)
    if known:
        topic = known.pop()
    mentions = topics(row.title + " " + row.excerpt)
    supplied = " ".join(data.facts.model_dump().values())
    if topics(supplied) - {topic} or MULTI.search(supplied):
        raise AppError("mixed_version", "请勿把其他版本的评测写入当前记录。", 422)
    if row.topic and topic != row.topic or mentions and topic not in mentions:
        raise AppError("wrong_version", "与原文标注的版本不符，请复查。", 409)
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
    db.add(Suppression(owner_id=owner, fingerprint=row.fingerprint))
    db.delete(row)
    log(db, owner, "public", "removed", key)


def guidance(topic, rows):
    if rows[0].kind == "practice":
        return [], "读原文，确认场景与步骤后，可整理为自己的方法。", [rows[0].id]
    if not topic:
        return ["缺少唯一可核对的模型版本"], "先核对原文，暂不用于版本比较。", [rows[0].id]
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
    return gaps, suggestion, [item.id for item in rows if item.kind != "lead"] or [rows[0].id]


def topic_clause():
    return case((Article.topic == "", Article.id), else_=Article.topic)


def group(db, owner, topic_key, offset=0):
    filters = (Article.owner_id == owner, active_article(owner), topic_clause() == topic_key)
    rank = (
        func.row_number()
        .over(partition_by=Article.kind, order_by=(Article.published_at.desc(), Article.id))
        .label("pos")
    )
    ranked = select(Article.id, rank).where(*filters).subquery()
    # Interleave evidence types so the first page cannot be crowded out by comments.
    query = (
        select(Article, Bookmark)
        .join(ranked, ranked.c.id == Article.id)
        .outerjoin(Bookmark, (Bookmark.owner_id == owner) & (Bookmark.article_id == Article.id))
        .where(Article.owner_id == owner)
        .order_by(ranked.c.pos, Article.published_at.desc(), Article.id)
    )
    entries = [
        evidence(row, mark, db) for row, mark in db.execute(query.offset(offset).limit(PER_GROUP))
    ]
    if not entries:
        raise AppError("not_found", "此页没有可用资料。", 404)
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
        total=db.scalar(select(func.count()).select_from(ranked)),
    )


def page(db, owner, q="", offset=0, channel=None):
    terms = topics(q)
    words = q.strip().lower()
    exact = terms.pop() if len(terms) == 1 and MODEL.fullmatch(normalize_topic(q)) else None
    options = preferences.current(db, owner) if not words else None
    order = preferences.order(options, Article.topic, Article.title, Article.excerpt)
    key = topic_clause().label("group_key")
    filters = [Article.owner_id == owner, active_article(owner)]
    if channel:
        filters.append(Article.channel == channel)
    if exact:
        filters.append(Article.topic == exact)
    elif words:
        filters.append(
            or_(
                *(
                    func.instr(func.lower(c), words) > 0
                    for c in (
                        Article.title,
                        Article.topic,
                        Article.excerpt,
                        func.json_extract(Article.facts, "$.task"),
                        func.json_extract(Article.facts, "$.result"),
                    )
                )
            )
        )
    matches = select(key).where(*filters).group_by(key)
    total = db.scalar(select(func.count()).select_from(matches.subquery()))
    keys = db.scalars(
        matches.order_by(
            *(func.min(field) for field in order), func.max(Article.published_at).desc(), key
        )
        .offset(offset)
        .limit(PAGE)
    )
    return NewsPage(
        groups=[group(db, owner, k) for k in list(keys)],
        total=total,
        offset=offset,
        personalized=bool(order),
    )
