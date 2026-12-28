"""Narrow a public brief plus specifically approved summaries to one device's scope.

Source and approval checks belong to the reader transaction. Never take a research
excerpt or a project field from a desktop Reading, even if that category is enabled.
"""

from collections.abc import Sequence
from typing import Protocol
from urllib.parse import unquote, urlsplit

from app.schemas.briefs import Action, IssueTime, Reading, ReadingItem
from app.schemas.insights import PressItem
from app.services.permissions import UNSAFE
from app.tools.daily import public_link
from app.tools.documents import private_text


class Scope(Protocol):
    public_news: bool
    research: bool
    projects: bool
    research_items: Sequence[ReadingItem]
    project_items: Sequence[Action]


def _issue(row: IssueTime | None) -> IssueTime | None:
    if row is None:
        return None
    # The issue boundary is public. Actual wake-up / generation times are not.
    return IssueTime(
        kind=row.kind, start_at=row.start_at, cutoff=row.cutoff, created_at=row.cutoff, catch_up=False
    )


def safe_fields(*fields: str) -> bool:
    return not any(private_text(text) or UNSAFE.search(text) for text in fields)


def _news(row: PressItem) -> PressItem:
    # One result per public slot, even for a removed item. This keeps the news
    # cursor advancing without exposing stale fields or personal review text.
    if row.state != "available":
        return PressItem(state=row.state)
    if row.source == "Grok Bot 日报 · 本人核对":
        return PressItem(state="corrected")
    if row.source != "Grok Bot 日报" or not safe_fields(row.title, row.topic, row.excerpt):
        return PressItem(state="withdrawn")
    link = public_link(row.url)
    if link and not safe_fields(unquote(urlsplit(link).path)):
        link = ""
    return PressItem(
        state="available",
        title=row.title,
        topic=row.topic,
        kind=row.kind,
        excerpt=row.excerpt,
        url=link,
        source=row.source,
        published_at=row.published_at,
        stated_date=row.stated_date,
        stated_time=row.stated_time,
    )


def project(reading: Reading, scope: Scope) -> Reading:
    """Build a fresh response from an explicit field list. Never mutate shared pages."""
    public = scope.public_news is True
    first = reading.issue is None and reading.offset == 0 and reading.news_offset == 0
    items = []
    actions = []
    if first and scope.research is True:
        items = [
            ReadingItem(
                state="available",
                category="report",
                title="研究摘要",
                excerpt=item.excerpt,
                published_at=item.published_at,
            )
            for item in scope.research_items
            if item.state == "available" and item.excerpt and safe_fields(item.title, item.excerpt)
        ]
    if first and scope.projects is True:
        actions = [
            Action(
                name="项目摘要",
                stage=item.stage,
                confirmed_at=item.confirmed_at,
                next_step="",
                risk="",
                due=None,
                changed=False,
            )
            for item in scope.project_items
            if item.stage and safe_fields(item.stage)
        ]
    return Reading(
        as_of=reading.as_of,
        start_at=reading.start_at,
        next_at=reading.next_at,
        generating=False,
        last_success=None,
        latest=_issue(reading.latest) if public else None,
        history=[_issue(x) for x in reading.history] if public else [],
        more_history=reading.more_history if public else False,
        issue=_issue(reading.issue) if public else None,
        synced_at=None,
        incomplete=0,
        pending=0,
        actions=actions,
        items=items,
        total=len(items),
        offset=0,
        news=[_news(x) for x in reading.news] if public else [],
        news_total=reading.news_total if public else 0,
        news_offset=reading.news_offset if public else 0,
    )
