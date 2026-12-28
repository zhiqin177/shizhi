"""Reusable methods, with user-authored notes kept separate from public evidence."""

import json
import re
from functools import lru_cache

from sqlalchemy import select

from app.core.config import BACKEND
from app.core.errors import AppError
from app.models.insights import Article, Bookmark
from app.models.library import Project
from app.repositories.audit import log
from app.repositories.owned import owned
from app.schemas.insights import Method, MethodPage, SavedPage, SavedView
from app.services import daily_original
from app.services.news import active_article, evidence
from app.services.research import normalized
from app.tools.daily import DEFAULT_TITLE
from app.tools.documents import private_text

PAGE = 20


@lru_cache(maxsize=1)
def builtins():
    values = json.loads((BACKEND / "app/resources/methods.json").read_text(encoding="utf-8"))
    return {row["key"]: Method.model_validate(row) for row in values}


def compact(text):
    return re.sub(r"[\W_]+", "", normalized(text))


def score(q, method):
    words = compact(q)
    if not words:
        return 0
    title = compact(method.title)
    if words == title:
        return 1000
    matches = [len(t) for term in method.terms if (t := compact(term)) and t in words]
    if matches:
        return 100 + max(matches)
    if len(words) >= 2 and words in title:
        return 50
    if len(words) >= 2 and any(words in compact(t) for t in method.terms):
        return 20
    return 0


def as_method(mark, article=None, *, archived=False, source=DEFAULT_TITLE):
    if mark.recipe and article:
        return Method(
            key=mark.target,
            terms=[mark.recipe["title"]],
            source="旧版日报 · 本人整理，仅供回查" if archived else source + " · 本人整理",
            url=article.url,
            saved_version=mark.version,
            project_id=mark.project_id,
            article_version=article.version,
            **mark.recipe,
        )
    base = builtins().get(mark.target)
    if base:
        return base.model_copy(update={"saved_version": mark.version, "project_id": mark.project_id})
    return None


def methods(db, owner, q):
    available = builtins().copy()
    archived = set()
    query = (
        select(Bookmark, Article, active_article(owner))
        .outerjoin(Article, (Article.id == Bookmark.article_id) & (Article.owner_id == owner))
        .where(Bookmark.owner_id == owner)
        .order_by(Bookmark.updated_at.desc())
    )
    for batch in db.execute(query).partitions(PAGE):
        recipes = [a for m, a, active in batch if m.recipe and a and active]
        _, labels = daily_original.cited(db, owner, recipes)
        for mark, article, active in batch:
            if article and not active:
                archived.add(mark.target)
            item = as_method(
                mark, article, archived=not active, source=labels.get(mark.article_id, DEFAULT_TITLE)
            )
            if item:
                available[item.key] = item
    items = list(available.values())
    if q.strip():
        ranked = [(score(q, item), item) for item in items]
        items = [item for weight, item in sorted(ranked, key=lambda pair: -pair[0]) if weight]
    items.sort(key=lambda item: item.key in archived)
    if not items:
        note = "暂无能直接回答这项任务的方法。请补充任务，或从已核对的产品实践文章整理新方法。"
    elif any(item.key in archived for item in items):
        note = "旧版日报已修订，相关个人整理仅供回查，请先核对最新出处。"
    else:
        note = "内置步骤、例子与模板由拾知整理。适用范围以原文和你的任务为准。"
    return MethodPage(items=items, note=note)


def card(db, mark, article, project, *, sources=None):
    channels, citations = sources or daily_original.cited(
        db, mark.owner_id, [article] if article else []
    )
    doc = evidence(article, mark, db, source=channels[article.id]) if article else None
    method = as_method(
        mark,
        article,
        archived=bool(doc and doc.archived),
        source=citations.get(mark.article_id, DEFAULT_TITLE),
    )
    if not doc and not method:
        raise AppError("not_found", "这条收藏的来源已不可用。", 404)
    return SavedView(
        target=mark.target,
        version=mark.version,
        title=method.title if method else doc.title,
        excerpt=method.applies if method else doc.excerpt,
        source=method.source if method else doc.source,
        url=method.url if method else doc.url,
        kind="recipe" if mark.recipe else "method" if method else "article",
        project_id=project.id if project else None,
        project_name=project.name if project else None,
        evidence=doc,
        method=method,
        updated_at=mark.updated_at,
    )


def _cards(db, owner, query):
    for batch in db.execute(query).partitions(PAGE):
        sources = daily_original.cited(db, owner, [a for _, a, _ in batch if a])
        for mark, article, project in batch:
            if not mark.article_id or article:
                yield card(db, mark, article, project, sources=sources)


def saved(db, owner, q, project_id, offset):
    query = (
        select(Bookmark, Article, Project)
        .outerjoin(Article, (Article.id == Bookmark.article_id) & (Article.owner_id == owner))
        .outerjoin(Project, (Project.id == Bookmark.project_id) & (Project.owner_id == owner))
        .where(Bookmark.owner_id == owner)
        .order_by(Bookmark.updated_at.desc(), Bookmark.id)
    )
    if project_id:
        owned(db, Project, owner, project_id)
        query = query.where(Bookmark.project_id == project_id)
    items = []
    count = 0
    for row in _cards(db, owner, query):
        if q.strip():
            words = [row.title, row.excerpt, row.source, row.project_name or ""]
            if row.evidence:
                doc = row.evidence
                words.extend((doc.title, doc.topic, doc.excerpt, *doc.facts.model_dump().values()))
            if row.method:
                words.extend(
                    [row.method.example, row.method.template, *row.method.steps, *row.method.terms]
                )
            if normalized(q) not in normalized(" ".join(words)):
                continue
        if offset <= count < offset + PAGE:
            items.append(row)
        count += 1
    return SavedPage(items=items, total=count, offset=offset)


def find(db, owner, target, version):
    mark = db.scalar(select(Bookmark).where(Bookmark.owner_id == owner, Bookmark.target == target))
    if (mark.version if mark else 0) != version:
        raise AppError("stale_version", "这条收藏已变化，请刷新后重新核对。", 409)
    return mark


def save(db, owner, target, data, now):
    mark = find(db, owner, target, data.version)
    article = None
    if target not in builtins():
        article = owned(db, Article, owner, target, data.article_version)
        if data.article_version is None:
            raise AppError("missing_version", "请先核对资讯版本。", 422)
    elif data.article_version is not None:
        raise AppError("invalid_input", "内置方法不使用文章版本。", 422)
    if data.recipe:
        if not article or article.kind != "practice":
            raise AppError("wrong_role", "仅能依据产品实践原文整理新方法。", 422)
        if any(
            private_text(v)
            for v in (
                data.recipe.title,
                data.recipe.applies,
                data.recipe.limit,
                *data.recipe.steps,
                data.recipe.example,
                data.recipe.template,
            )
        ):
            raise AppError("sensitive", "请勿在方法里填写凭据。", 422)
    project = owned(db, Project, owner, data.project_id) if data.project_id else None
    if project and project.state != "active" and (not mark or mark.project_id != project.id):
        raise AppError("not_followed", "只能关联本人已选择跟进的项目。", 409)
    if not mark:
        mark = Bookmark(
            owner_id=owner,
            target=target,
            created_at=now,
            version=0,
            article_id=article.id if article else None,
        )
        db.add(mark)
    mark.version += 1
    mark.updated_at = now
    mark.project_id = data.project_id
    if data.recipe:
        mark.recipe = data.recipe.model_dump()
    db.flush()
    log(db, owner, "bookmark", "recipe" if data.recipe else "saved", mark.id)
    return card(db, mark, article, project)


def discard(db, owner, target, data):
    mark = find(db, owner, target, data.version)
    if not mark:
        raise AppError("not_found", "未找到这条收藏。", 404)
    db.delete(mark)
    log(db, owner, "bookmark", "removed", mark.id)
