"""Local reading progress and pinned conversations. Keep no second copy of a source."""

from sqlalchemy import ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.library import Mutable, Owned
from app.models.tables import Base


class ReadingPlace(Owned, Mutable, Base):
    __tablename__ = "reading_places"
    __table_args__ = (UniqueConstraint("owner_id", "entry_id", name="uq_place_entry"),)
    entry_id: Mapped[str] = mapped_column(ForeignKey("library_entries.id", ondelete="CASCADE"))
    pin_id: Mapped[str] = mapped_column(ForeignKey("reading_pins.id", ondelete="CASCADE"), index=True)
    pin_version: Mapped[int]


class Dialogue(Owned, Mutable, Base):
    __tablename__ = "reading_dialogues"
    __table_args__ = (
        UniqueConstraint("owner_id", "request_id", name="uq_dialogue_request"),
        Index("ix_dialogues_owner_time", "owner_id", "updated_at", "id"),
    )
    pin_id: Mapped[str] = mapped_column(ForeignKey("reading_pins.id", ondelete="CASCADE"), index=True)
    pin_version: Mapped[int]
    request_id: Mapped[str] = mapped_column(String(32))
    opening_digest: Mapped[str] = mapped_column(String(64))
    scope: Mapped[str] = mapped_column(String(16))
    draft: Mapped[str] = mapped_column(Text)
    turn_count: Mapped[int] = mapped_column(default=0)


class ReadingTurn(Owned, Base):
    __tablename__ = "reading_turns"
    __table_args__ = (
        UniqueConstraint("dialogue_id", "number", name="uq_reading_turn_number"),
        UniqueConstraint("owner_id", "request_id", name="uq_reading_turn_request"),
    )
    dialogue_id: Mapped[str] = mapped_column(ForeignKey("reading_dialogues.id", ondelete="CASCADE"))
    number: Mapped[int]
    request_id: Mapped[str] = mapped_column(String(32))
    draft_version: Mapped[int]
    scope: Mapped[str] = mapped_column(String(16))
    question: Mapped[str] = mapped_column(Text)
    result: Mapped[str] = mapped_column(String(20))
    start: Mapped[int | None]
    end: Mapped[int | None]
    fingerprint: Mapped[str] = mapped_column(String(64))


class ReadingEvidence(Owned, Base):
    """A durable dispatch claim. Never store source text or provider replies."""

    __tablename__ = "reading_evidence"
    __table_args__ = (
        UniqueConstraint("dialogue_id", "draft_version", name="uq_evidence_version"),
        UniqueConstraint("owner_id", "request_id", name="uq_evidence_request"),
    )
    dialogue_id: Mapped[str] = mapped_column(ForeignKey("reading_dialogues.id", ondelete="CASCADE"))
    draft_version: Mapped[int]
    request_id: Mapped[str] = mapped_column(String(32))
    binding: Mapped[str] = mapped_column(String(64))
    anchor: Mapped[str] = mapped_column(String(64))
    result: Mapped[str | None] = mapped_column(Text)
    fingerprint: Mapped[str] = mapped_column(String(64))
