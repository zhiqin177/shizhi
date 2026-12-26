"""Owned capability generations and immutable, version-bound task envelopes."""

from sqlalchemy import Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.library import Mutable, Owned
from app.models.task_receipts import Base


class SkillSetting(Owned, Mutable, Base):
    __tablename__ = "skill_settings"
    __table_args__ = (UniqueConstraint("owner_id", "skill", name="uq_owner_skill"),)

    skill: Mapped[str] = mapped_column(String(40))
    enabled: Mapped[bool]
    uses: Mapped[int] = mapped_column(default=0)


class SkillTask(Owned, Mutable, Base):
    __tablename__ = "skill_tasks"
    __table_args__ = (Index("ix_skill_tasks_list", "owner_id", "created_at", "id"),)

    skill: Mapped[str] = mapped_column(String(40))
    generation: Mapped[int]
    project_id: Mapped[str | None] = mapped_column(String(32))
    project_version: Mapped[int | None]
    role: Mapped[str] = mapped_column(String(20))
    target: Mapped[str | None] = mapped_column(String(80))
    instruction: Mapped[str] = mapped_column(Text)
    state: Mapped[str] = mapped_column(String(16), default="draft")
