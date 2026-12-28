"""Join existing phone-safe pages in one snapshot without exposing desktop sources."""

from app.schemas.briefs import (
    PhoneNewsWindow,
    PhonePublicStory,
    PhoneStory,
    PhoneWindow,
    Query,
    ReadingItem,
)
from app.services import briefs, phone_projection
from app.services.phone_keys import denied
from app.services.phone_original import news_story, public_originals
from app.services.reading_time import reading_time
from app.tools.daily import local


def _card(value, news, today=None, *, approved_section=None):
    if value.state != "available":
        return PhoneStory(section=None, day=None, story=value)
    # Only use fields already authorized for this device. A summary carries
    # the time of approval, never an inferred publication or source update.
    timed = False
    stamp = value.published_at
    if approved_section:
        section = approved_section
        basis = "confirmed"
    elif news:
        section = {"practice": "product", "benchmark": "tech"}.get(value.kind, "news")
        basis = "original" if value.stated_date else "daily"
        timed = value.stated_date and value.stated_time
    else:
        section = {"question": "research", "investigation": "product", "competitor": "product"}.get(
            value.category, "tech"
        )
        basis = "record"
    if not stamp and not approved_section:
        stamp, basis = value.received_at, "record"
    info = reading_time(stamp, today, basis=basis, stated_time=timed)
    day = info.datetime[:10] if info.datetime else None
    return PhoneStory(section=section, day=day, story=value, time_info=info)


def feed(db, owner, query, now, scope, *, originals=False):
    # Only the already paired device's read projection. Never call the desktop feed
    # here: it may contain full text, library keys, annotations and local project links.
    if query.before is not None or (originals and (scope.legacy or not scope.public_news)):
        raise denied()
    cursor = Query(cutoff=query.cutoff, offset=query.offset, news_offset=query.news_offset)
    today = local(now).date()
    items = []
    for _ in range(3):
        refs = [] if originals else None
        page = briefs.reading(
            db,
            owner,
            now=now,
            legacy_receipts=scope.legacy,
            news_refs=refs,
            cutoff=cursor.cutoff,
            before=cursor.cutoff,
            offset=cursor.offset,
            news_offset=cursor.news_offset,
        )
        if scope.legacy:
            items.extend(_card(item, False, today) for item in page.items)
        else:
            page = phone_projection.project(page, scope)
            for item in page.items:
                items.append(_card(item, False, today, approved_section="research"))
            for action in page.actions:
                item = ReadingItem(
                    state="available",
                    category="report",
                    title="项目摘要",
                    excerpt=action.stage,
                    published_at=action.confirmed_at,
                )
                items.append(_card(item, False, today, approved_section="product"))
        if originals:
            projected = [news_story(item) for item in page.news]
            for item, proof in public_originals(db, owner, projected, refs, scope):
                card = _card(item, True, today)
                items.append(
                    PhonePublicStory(**card.model_dump(), original=proof) if proof is not None else card
                )
        else:
            items.extend(_card(item, True, today) for item in page.news)
        more = cursor.offset + len(page.items) if scope.legacy else 0
        news_more = cursor.news_offset + len(page.news)
        if (scope.legacy and more < page.total) or news_more < page.news_total:
            cursor = Query(cutoff=cursor.cutoff, offset=more, news_offset=news_more)
            break
        if not page.history:
            cursor = None
            break
        cursor = Query(cutoff=page.history[0].cutoff)
        if len(items) >= briefs.PAGE:
            break
    items.sort(key=lambda r: r.story.received_at or r.story.published_at or 0, reverse=True)
    window = PhoneNewsWindow if originals else PhoneWindow
    return window(today=today.isoformat(), items=items, next_page=cursor)
