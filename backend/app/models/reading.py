"""A pin references one version of a passage. Figures belong to occurrences, not files."""

from sqlalchemy import ForeignKey, Index, LargeBinary, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.library import Mutable, Owned
from app.models.tables import Base


class ReadingPin(Owned, Mutable, Base):
    __tablename__ = "reading_pins"
    __table_args__ = (Index("ix_reading_owner_time", "owner_id", "created_at", "id"),)
    entry_id: Mapped[str] = mapped_column(ForeignKey("library_entries.id", ondelete="CASCADE"))
    binding: Mapped[str] = mapped_column(String(1024))
    fingerprint: Mapped[str] = mapped_column(String(64))


class ReadingFigure(Owned, Mutable, Base):
    __tablename__ = "reading_figures"
    __table_args__ = (Index("ix_reading_owner_pin", "owner_id", "pin_id", "created_at", "id"),)
    pin_id: Mapped[str] = mapped_column(ForeignKey("reading_pins.id", ondelete="CASCADE"))
    binding: Mapped[str] = mapped_column(String(1024))
    fingerprint: Mapped[str] = mapped_column(String(64))
    original: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)


class FavoriteRun(Base):
    """Only the most recent unbroken sequence of favorite-only updates."""

    __tablename__ = "reading_favorite_runs"
    entry_id: Mapped[str] = mapped_column(
        ForeignKey("library_entries.id", ondelete="CASCADE"), primary_key=True
    )
    owner_id: Mapped[str] = mapped_column(String(48), primary_key=True)
    start_version: Mapped[int]
    end_version: Mapped[int]


class Translation(Owned, Base):
    """One confirmed translation per revision. The source stays in the pinned entry."""

    __tablename__ = "reading_translations"
    __table_args__ = (
        Index("uq_translation_revision", "pin_id", "pin_version", unique=True),
        Index("uq_translation_request", "owner_id", "request_id", unique=True),
    )
    pin_id: Mapped[str] = mapped_column(ForeignKey("reading_pins.id", ondelete="CASCADE"))
    pin_version: Mapped[int]
    request_id: Mapped[str] = mapped_column(String(32))
    instance: Mapped[str] = mapped_column(String(32))
    binding: Mapped[str] = mapped_column(String(64))
    fingerprint: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16))
    result: Mapped[str | None] = mapped_column(String(4096))
