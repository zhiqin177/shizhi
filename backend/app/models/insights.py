"""Per-owner Grok Bot results, explicit reading choices and saved public material."""

from typing import Any

from sqlalchemy import JSON, BigInteger, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.briefs import Base
from app.models.library import Mutable, Owned


class Article(Owned, Mutable, Base):
    __tablename__ = "public_articles"
    __table_args__ = (
        UniqueConstraint("owner_id", "fingerprint", name="uq_public_origin"),
        Index("ix_public_date", "owner_id", "published_at"),
        Index("ix_public_topic", "owner_id", "topic", "published_at"),
        Index("ix_public_arrival", "owner_id", "updated_at"),
    )
    channel: Mapped[str] = mapped_column(String(16))
    stated_date: Mapped[bool] = mapped_column(default=False)
    stated_time: Mapped[bool] = mapped_column(default=False, server_default="0")
    fingerprint: Mapped[str] = mapped_column(String(64))
    url: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(String(300))
    excerpt: Mapped[str] = mapped_column(Text)
    published_at: Mapped[int] = mapped_column(BigInteger)
    kind: Mapped[str] = mapped_column(String(16))
    topic: Mapped[str] = mapped_column(String(120))
    facts: Mapped[dict[str, str]] = mapped_column(JSON, default=dict)
    reviewed: Mapped[bool] = mapped_column(default=False)


class ArticleOrigin(Owned, Base):
    __tablename__ = "daily_origins"
    __table_args__ = (
        UniqueConstraint("owner_id", "entry_id", "article_id", name="uq_daily_trace"),
        Index("ix_daily_article", "owner_id", "article_id"),
    )
    current: Mapped[bool] = mapped_column(default=True)
    entry_id: Mapped[str] = mapped_column(ForeignKey("library_entries.id", ondelete="CASCADE"))
    article_id: Mapped[str] = mapped_column(ForeignKey("public_articles.id", ondelete="CASCADE"))


class Bookmark(Owned, Mutable, Base):
    __tablename__ = "public_bookmarks"
    __table_args__ = (UniqueConstraint("owner_id", "target", name="uq_saved_target"),)
    target: Mapped[str] = mapped_column(String(48))
    project_id: Mapped[str | None] = mapped_column(ForeignKey("projects.id", ondelete="SET NULL"))
    article_id: Mapped[str | None] = mapped_column(ForeignKey("public_articles.id", ondelete="CASCADE"))
    recipe: Mapped[dict[str, Any] | None] = mapped_column(JSON)


class Preference(Owned, Mutable, Base):
    __tablename__ = "reading_preferences"
    __table_args__ = (UniqueConstraint("owner_id", name="uq_reading_choice"),)
    prefer: Mapped[list[str]] = mapped_column(JSON, default=list)
    reduce: Mapped[list[str]] = mapped_column(JSON, default=list)
    days: Mapped[int | None]
    paused: Mapped[bool] = mapped_column(default=False)
    confirmed_at: Mapped[int | None] = mapped_column(BigInteger)


class PressLine(Owned, Base):
    """Issue order and effective due badges only. No preference text or obsolete excerpt."""

    __tablename__ = "brief_public_lines"
    __table_args__ = (Index("ix_press_order", "owner_id", "issue_id", "position"),)
    issue_id: Mapped[str] = mapped_column(ForeignKey("brief_issues.id", ondelete="CASCADE"))
    position: Mapped[int]
    kind: Mapped[str] = mapped_column(String(12))
    article_id: Mapped[str | None] = mapped_column(
        ForeignKey("public_articles.id", ondelete="SET NULL")
    )
    article_version: Mapped[int | None]
    event_id: Mapped[str | None] = mapped_column(ForeignKey("project_events.id", ondelete="SET NULL"))


class NewsChange(Owned, Base):
    """A versioned decision, never a second copy of the article or report."""

    __tablename__ = "news_changes"
    __table_args__ = (
        UniqueConstraint("owner_id", "record", "revision", name="uq_news_revision"),
        Index("ix_news_event", "owner_id", "event", "topic", "current", "created_at", "id"),
        Index("ix_news_story", "owner_id", "fingerprint", "current"),
        Index("ix_news_card", "owner_id", "article_id"),
    )
    event: Mapped[str] = mapped_column(String(64))
    topic: Mapped[str] = mapped_column(String(84))
    record: Mapped[str] = mapped_column(String(64))
    publisher: Mapped[str] = mapped_column(String(64))
    study: Mapped[str] = mapped_column(String(64))
    role: Mapped[str] = mapped_column(String(32))
    stance: Mapped[str] = mapped_column(String(12))
    revision: Mapped[int]
    action: Mapped[str] = mapped_column(String(16))
    current: Mapped[bool]
    visible: Mapped[bool]
    request_digest: Mapped[str] = mapped_column(String(64))
    fingerprint: Mapped[str | None] = mapped_column(String(64))
    article_id: Mapped[str | None] = mapped_column(
        ForeignKey("public_articles.id", ondelete="SET NULL")
    )
    article_version: Mapped[int | None]
    origin_id: Mapped[str | None] = mapped_column(String(32))
    receipt_id: Mapped[str | None] = mapped_column(String(32))
    source_id: Mapped[str | None] = mapped_column(String(32))
