"""Owner-scoped text templates. No credential, task or dispatch data."""

from sqlalchemy import Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.library import Mutable, Owned
from app.models.tables import Base


class SkillDraft(Owned, Mutable, Base):
    __tablename__ = "skill_drafts"
    __table_args__ = (
        UniqueConstraint("owner_id", "name", name="uq_skill_draft_name"),
        Index("ix_skill_draft_list", "owner_id", "updated_at", "id"),
    )
    skill: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(60))
    description: Mapped[str] = mapped_column(Text)
    question: Mapped[str] = mapped_column(Text)
    constraints: Mapped[str] = mapped_column(Text)
    report_format: Mapped[str] = mapped_column(Text)
    # 0 is off. A positive value is valid only for this generation of the built-in switch.
    generation: Mapped[int] = mapped_column(default=0)
