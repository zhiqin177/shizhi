"""Private desktop-only directory grants, observations and user-confirmed bindings."""

from sqlalchemy import JSON, BigInteger, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.library import Mutable, Owned
from app.models.tables import Base


class ProjectRoot(Owned, Mutable, Base):
    __tablename__ = "project_roots"
    __table_args__ = (
        UniqueConstraint("owner_id", "identity", name="uq_project_root"),
        Index("ix_project_root_due", "automatic", "next_check"),
    )
    identity: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(100))
    location: Mapped[str] = mapped_column(Text)
    automatic: Mapped[bool]
    # A null time preserves the legacy automatic switch (manual or every 30 minutes).
    daily_at: Mapped[str | None] = mapped_column(String(5))
    attempted_at: Mapped[int | None] = mapped_column(BigInteger)
    checked_at: Mapped[int] = mapped_column(BigInteger)
    next_check: Mapped[int] = mapped_column(BigInteger)
    issue: Mapped[str | None] = mapped_column(String(40))


class ProjectSighting(Owned, Base):
    __tablename__ = "project_sightings"
    __table_args__ = (UniqueConstraint("owner_id", "root_id", "identity", name="uq_project_sighting"),)
    root_id: Mapped[str] = mapped_column(ForeignKey("project_roots.id", ondelete="CASCADE"))
    identity: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(100))
    location: Mapped[str] = mapped_column(Text)
    strength: Mapped[str] = mapped_column(String(8))
    signals: Mapped[list[str]] = mapped_column(JSON)
    shape: Mapped[str | None] = mapped_column(String(64))
    source_count: Mapped[int]
    latest_at: Mapped[int | None] = mapped_column(BigInteger)
    # Null means insufficient evidence. No activity is ever a project progress decision.
    source_changed: Mapped[bool | None] = mapped_column()
    ignored: Mapped[bool] = mapped_column(default=False)
    present: Mapped[bool] = mapped_column(default=True)


class ProjectBinding(Owned, Base):
    """Keep an opaque local identity after revocation, never a way to reopen the folder."""

    __tablename__ = "project_bindings"
    __table_args__ = (
        UniqueConstraint("owner_id", "identity", name="uq_project_binding_folder"),
        UniqueConstraint("owner_id", "project_id", name="uq_project_binding_project"),
    )
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    identity: Mapped[str] = mapped_column(String(64))
    shape: Mapped[str | None] = mapped_column(String(64))
