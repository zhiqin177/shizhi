"""Reading history stores positions, never a copy of a report."""

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.library import Mutable, Owned
from app.models.tables import Base


class ProjectIntro(Owned, Mutable, Base):
    __tablename__ = "reading_project_intros"
    __table_args__ = (UniqueConstraint("owner_id", "project_id", name="uq_project_intro"),)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    intro: Mapped[str] = mapped_column(String(500))


class Visit(Owned, Mutable, Base):
    __tablename__ = "reading_visits"
    __table_args__ = (
        UniqueConstraint("owner_id", "entry_id", name="uq_visit_entry"),
        UniqueConstraint("owner_id", "article_id", name="uq_visit_article"),
        CheckConstraint("(entry_id IS NULL) <> (article_id IS NULL)", name="ck_visit_source"),
        Index("ix_visit_order", "owner_id", "updated_at", "id"),
    )
    entry_id: Mapped[str | None] = mapped_column(ForeignKey("library_entries.id", ondelete="CASCADE"))
    article_id: Mapped[str | None] = mapped_column(ForeignKey("public_articles.id", ondelete="CASCADE"))
    source_version: Mapped[int]
    position: Mapped[int]

    @property
    def key(self):
        return "entry:" + self.entry_id if self.entry_id else "article:" + self.article_id
