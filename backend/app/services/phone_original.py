"""Re-check the exact approved public slot. Never project a desktop response.

Only a separate per-device approval can add text to public excerpts. If an original would add text
(e.g. the tail after a 360-character excerpt), a format negotiation cannot
authorize it. Do not label a partial value as a full original.
"""

from urllib.parse import unquote, urlsplit

from sqlalchemy import select

from app.models.insights import Article
from app.models.library import now_ms
from app.schemas.briefs import PhoneOriginal
from app.services import daily_original, news, phone_projection
from app.services.phone_copies import binding
from app.services.phone_keys import denied
from app.tools import daily


def news_story(item):
    """Narrow only the new projection to the links a reader may open.

    The older feed can carry a non-navigable placeholder. A rejected optional
    link must never invalidate or substitute a whole window of original text.
    """
    if not item.url:
        return item
    link = urlsplit(item.url)
    path = unquote(link.path)
    if (
        not link.hostname
        or item.url.endswith("?")
        or link.hostname.endswith((".test", ".example", ".invalid"))
        or any(ch.isspace() or 0x7F <= ord(ch) <= 0x9F for ch in path)
    ):
        return item.model_copy(update={"url": ""})
    return item


def public_originals(db, owner, stories, refs, scope):
    if refs is None or len(stories) != len(refs):
        raise denied()
    if not refs:
        return []
    cutoffs = {ref[2] for ref in refs}
    if len(cutoffs) != 1:
        raise denied()
    at = cutoffs.pop()
    ids = {key for (key, _, _), story in zip(refs, stories, strict=True) if story.state == "available"}
    rows = (
        {
            row.id: row
            for row in db.scalars(
                select(Article).where(
                    Article.owner_id == owner,
                    Article.id.in_(ids),
                    Article.reviewed.is_(False),
                    news.active_article(owner, before=at + 1),
                )
            )
        }
        if ids
        else {}
    )
    # Account for corroborating reports, including an older file that agrees
    # word for word with a newer native receipt. Do not export channel names.
    verified, channels = daily_original.attributed(db, owner, rows.values(), at) if rows else ({}, {})
    # An older edition must not bypass a subsequent conflicting receipt.
    approved = [row for key, row in rows.items() if key in scope.original_grants]
    current = daily_original.visible(db, owner, approved, now_ms()) if approved else {}
    out = []
    display = []
    for story, (key, version, _) in zip(stories, refs, strict=True):
        # The legacy source tag is an authorization marker, not proof that a
        # publisher is Grok. A file's name, location and type stay on the desk.
        # Only the post-authorization, opt-in news projection gets this label.
        if story.state == "available" and channels.get(key) != daily.CHANNEL_NAMES["grok_daily"]:
            story = story.model_copy(update={"source": "每日资讯"})
        display.append(story)
        if story.state != "available":
            out.append(None)
            continue
        row = rows.get(key)
        copy = verified.get(key)
        blank = PhoneOriginal(state="missing")
        if (
            not row
            or version != row.version
            or not copy
            or not story.kind
            or not story.source
            or story.title != row.title
            or story.excerpt != row.excerpt
            or story.published_at != row.published_at
        ):
            out.append(blank)
            continue
        if copy.state != "available":
            out.append(PhoneOriginal(state=copy.state))
            continue
        # Reconstitute separators within the old excerpt. Extra text requires
        # an independent, current match to the device-specific decision.
        same_copy = (
            scope.original_device
            and copy.report
            and current.get(key) == copy
            and scope.original_grants.get(key) == binding(owner, scope.original_device, row, copy)
        )
        if (
            not copy.report
            or not copy.text.strip()
            or len(copy.text) > 8192
            or (copy.text.replace("\n", " ") != story.excerpt and not same_copy)
            or not phone_projection.safe_fields(copy.text, story.source)
            or (story.url and story.url != copy.url)
        ):
            out.append(blank)
            continue
        out.append(PhoneOriginal(state="available", text=copy.text, source=story.source, url=story.url))
    return list(zip(display, out, strict=True))
