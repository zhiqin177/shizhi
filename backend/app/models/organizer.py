"""Derived notes have the same life cycle and owner as the underlying material."""

from sqlalchemy import JSON, BigInteger, CheckConstraint, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.insights import Base
from app.models.library import Owned


class OrganizerRun(Owned, Base):
    __tablename__ = "organizer_runs"
    __table_args__ = (Index("ix_organizer_batch", "owner_id", "batch", "created_at"),)
    batch: Mapped[str] = mapped_column(String(64))
    revision: Mapped[str] = mapped_column(String(32))
    config_revision: Mapped[str] = mapped_column(String(40))
    prompt: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(128))
    size: Mapped[int]
    state: Mapped[str] = mapped_column(String(16))
    approved_at: Mapped[int | None] = mapped_column(BigInteger)
    finished_at: Mapped[int | None] = mapped_column(BigInteger)
    error: Mapped[str] = mapped_column(String(40), default="")
    usage: Mapped[dict] = mapped_column(JSON, default=dict)


class OrganizerItem(Owned, Base):
    __tablename__ = "organizer_items"
    __table_args__ = (
        CheckConstraint("(article_id IS NULL) != (entry_id IS NULL)", name="one_input"),
        UniqueConstraint("run_id", "position", name="uq_organizer_position"),
        Index("ix_organizer_news", "owner_id", "article_id"),
        Index("ix_organizer_research", "owner_id", "entry_id"),
    )
    run_id: Mapped[str] = mapped_column(ForeignKey("organizer_runs.id", ondelete="CASCADE"))
    position: Mapped[int]
    article_id: Mapped[str | None] = mapped_column(ForeignKey("public_articles.id", ondelete="CASCADE"))
    entry_id: Mapped[str | None] = mapped_column(ForeignKey("library_entries.id", ondelete="CASCADE"))
    source_version: Mapped[int]
    fingerprint: Mapped[str] = mapped_column(String(64))
    note: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
