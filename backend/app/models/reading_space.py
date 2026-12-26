"""A local reader's display settings and last selected companion conversation."""

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.tables import Base


class ReadingSpace(Base):
    __tablename__ = "reading_spaces"
    owner_id: Mapped[str] = mapped_column(String(48), primary_key=True)
    settings_version: Mapped[int] = mapped_column(default=1)
    session_version: Mapped[int] = mapped_column(default=1)
    preferences: Mapped[str | None] = mapped_column(Text)
    dialogue_id: Mapped[str | None] = mapped_column(
        ForeignKey("reading_dialogues.id", ondelete="SET NULL"), index=True
    )
