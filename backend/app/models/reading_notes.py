"""Each thought belongs to its author. A removed source cannot restore an old quotation."""

from sqlalchemy import ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.library import Mutable, Owned
from app.models.tables import Base


class ReadingNote(Owned, Mutable, Base):
    __tablename__ = "reading_notes"
    __table_args__ = (Index("ix_reading_notes_list", "owner_id", "created_at", "id"),)
    pin_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("reading_pins.id", ondelete="SET NULL"), index=True
    )
    pin_version: Mapped[int]
    thought: Mapped[str] = mapped_column(Text)
