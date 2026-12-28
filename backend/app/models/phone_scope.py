"""Device-specific capabilities. Only the migration can create a legacy grant."""

from sqlalchemy import JSON, Boolean, CheckConstraint, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.library import Mutable, Owned
from app.models.tables import Base


class PhoneScope(Mutable, Base):
    __tablename__ = "phone_scopes"
    phone_id: Mapped[str] = mapped_column(
        ForeignKey("phone_devices.id", ondelete="CASCADE"), primary_key=True
    )
    owner_id: Mapped[str] = mapped_column(String(48))
    legacy: Mapped[bool] = mapped_column(Boolean, default=False)
    public_news: Mapped[bool] = mapped_column(Boolean, default=True)
    research: Mapped[bool] = mapped_column(Boolean, default=False)
    projects: Mapped[bool] = mapped_column(Boolean, default=False)


class PhoneSummary(Owned, Base):
    __tablename__ = "phone_summaries"
    __table_args__ = (
        CheckConstraint("(entry_id IS NULL) <> (project_id IS NULL)", name="ck_phone_summary_target"),
        UniqueConstraint("phone_id", "entry_id", name="uq_phone_summary_entry"),
        UniqueConstraint("phone_id", "project_id", name="uq_phone_summary_project"),
    )
    phone_id: Mapped[str] = mapped_column(ForeignKey("phone_devices.id", ondelete="CASCADE"))
    entry_id: Mapped[str | None] = mapped_column(ForeignKey("library_entries.id", ondelete="CASCADE"))
    project_id: Mapped[str | None] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    source_version: Mapped[int]
    intro_version: Mapped[int] = mapped_column(default=0, server_default="0")
    progress: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    summary: Mapped[str] = mapped_column(String(140))


class PhonePublicCopy(Base):
    """A device-bound approval receipt, without article text or enclosing edition."""

    __tablename__ = "phone_public_copies"
    phone_id: Mapped[str] = mapped_column(
        ForeignKey("phone_devices.id", ondelete="CASCADE"), primary_key=True
    )
    article_id: Mapped[str] = mapped_column(
        ForeignKey("public_articles.id", ondelete="CASCADE"), primary_key=True
    )
    owner_id: Mapped[str] = mapped_column(String(48))
    approval: Mapped[str] = mapped_column(String(64))
