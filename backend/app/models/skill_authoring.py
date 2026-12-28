"""Durable confirmation and terminal state. Unaccepted prose is never written to disk."""

from sqlalchemy import CheckConstraint, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.library import Owned
from app.models.tables import Base


class Authoring(Owned, Base):
    __tablename__ = "skill_authoring"
    __table_args__ = (
        Index("ix_skill_author_expiry", "owner_id", "created_at"),
        CheckConstraint(
            "status IN ('preview','pending','done','failed','cancelled','delivered')",
            name="ck_skill_author_status",
        ),
    )
    session_tag: Mapped[str] = mapped_column(String(64))
    binding: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16))
