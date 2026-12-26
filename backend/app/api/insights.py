"""Local administration only. No public feed, memory or bookmark operations on the phone host."""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Request
from sqlalchemy import select

from app.api.library import FreshReader, protect
from app.api.routes import JobID, Owner
from app.core.errors import AppError
from app.models.insights import Article
from app.repositories.owned import owned, writing
from app.schemas import insights as spec
from app.schemas import news_changes as changes
from app.schemas.contracts import ErrorBody
from app.schemas.library import Decision, Deleted, Identifier
from app.services import methods, news, news_changes, preferences
from app.services.phones import snapshot

router = APIRouter(
    prefix="/api/v1",
    dependencies=[Depends(protect)],
    responses={
        code: {"model": ErrorBody} for code in (400, 401, 403, 404, 409, 413, 415, 422, 429, 500, 503)
    },
)
Search = Annotated[str, Query(max_length=140)]
Offset = Annotated[int, Query(ge=0, le=10000000)]
Target = Annotated[str, Path(pattern=r"^(?:[a-f0-9]{32}|[a-z][a-z-]{1,30})$")]


@router.get("/news")
def stories(
    request: Request,
    owner: Owner,
    q: Search = "",
    offset: Offset = 0,
    channel: spec.Channel | None = None,
) -> spec.NewsPage:
    with snapshot(request.app.state.db) as db:
        return news.page(db, owner, q, offset, channel)


@router.get("/news/{key}")
def more(key: JobID, request: Request, owner: Owner, offset: Offset = 0) -> spec.TopicView:
    with snapshot(request.app.state.db) as db:
        article = owned(db, Article, owner, key)
        if not db.scalar(select(Article.id).where(Article.id == key, news.active_article(owner))):
            raise AppError("archived", "这条资讯所在的日报已修订，请查看最新版本。", 409)
        return news.group(db, owner, news.group_key(article), offset)


@router.put("/news/{key}/evidence")
def review(key: JobID, data: spec.Review, request: Request, owner: Owner) -> spec.Evidence:
    state = request.app.state
    with writing(state.db) as db:
        return news.review(db, owner, key, data, state.scheduler.clock())


@router.delete("/news/{key}")
def remove(key: JobID, data: Decision, request: Request, owner: Owner) -> Deleted:
    with writing(request.app.state.db) as db:
        news.remove(db, owner, key, data)
        return Deleted()


@router.get("/methods")
def lookup(request: Request, owner: Owner, q: Search = "") -> spec.MethodPage:
    with snapshot(request.app.state.db) as db:
        return methods.methods(db, owner, q)


@router.get("/bookmarks")
def saved(
    request: Request,
    owner: Owner,
    q: Search = "",
    project_id: Identifier | None = None,
    offset: Offset = 0,
) -> spec.SavedPage:
    with snapshot(request.app.state.db) as db:
        return methods.saved(db, owner, q, project_id, offset)


@router.put("/bookmarks/{target}")
def bookmark(target: Target, data: spec.Save, request: Request, owner: Owner) -> spec.SavedView:
    state = request.app.state
    with writing(state.db) as db:
        return methods.save(db, owner, target, data, state.scheduler.clock())


@router.delete("/bookmarks/{target}")
def forget(target: Target, data: Decision, request: Request, owner: Owner) -> Deleted:
    with writing(request.app.state.db) as db:
        methods.discard(db, owner, target, data)
        return Deleted()


@router.get("/preferences")
def choices(request: Request, owner: Owner) -> spec.Preferences:
    with request.app.state.db() as db:
        return preferences.view(preferences.get(db, owner))


def edit_preferences(request, owner, data, action):
    state = request.app.state
    with writing(state.db) as db:
        return preferences.change(db, owner, data, action, state.scheduler.clock())


@router.put("/preferences")
def save(data: spec.SavePreferences, request: Request, owner: Owner) -> spec.Preferences:
    return edit_preferences(request, owner, data, "save")


@router.post("/preferences/pause")
def toggle(data: spec.Pause, request: Request, owner: Owner) -> spec.Preferences:
    return edit_preferences(request, owner, data, "pause")


@router.delete("/preferences")
def clear(data: Decision, request: Request, owner: Owner) -> spec.Preferences:
    return edit_preferences(request, owner, data, "clear")


@router.post("/news/changes")
def record_change(data: changes.NewsDecision, request: Request, owner: Owner) -> changes.Recorded:
    state = request.app.state
    return news_changes.record(state.db, owner, data, state.scheduler.clock())


def _timeline(data: changes.NewsTimelineQuery, request: Request, owner: Owner):
    return owner, news_changes.timeline(request.app.state.db, owner, data)


@router.post("/news/timeline")
def timeline(
    result: Annotated[tuple[str, changes.Timeline], Depends(_timeline)], reader: FreshReader
) -> changes.Timeline:
    if result[0] != reader:
        raise AppError("unauthorized", "请重新登录。", 401)
    return result[1]


def _directory(data: changes.Lookup, request: Request, owner: Owner):
    return owner, news_changes.directory(request.app.state.db, owner, data)


@router.post("/news/records")
def directory(
    result: Annotated[tuple[str, changes.Directory], Depends(_directory)], reader: FreshReader
) -> changes.Directory:
    if result[0] != reader:
        raise AppError("unauthorized", "请重新登录。", 401)
    return result[1]
