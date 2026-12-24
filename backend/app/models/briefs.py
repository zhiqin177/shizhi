"""Persist references, never a second copy of a removed document or a bearer credential."""

from sqlalchemy import BigInteger, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.library import Owned
from app.models.tables import Base


class BriefClock(Owned, Base):
    __tablename__ = "brief_clocks"
    __table_args__ = (UniqueConstraint("owner_id", name="uq_brief_clock"),)
    next_at: Mapped[int] = mapped_column(BigInteger)


class Issue(Owned, Base):
    __tablename__ = "brief_issues"
    __table_args__ = (UniqueConstraint("owner_id", "cutoff", name="uq_brief_cutoff"),)
    cutoff: Mapped[int] = mapped_column(BigInteger)
    pending: Mapped[int]
    incomplete: Mapped[int]
    synced_at: Mapped[int | None] = mapped_column(BigInteger)


class IssueLine(Owned, Base):
    __tablename__ = "brief_lines"
    __table_args__ = (
        Index("ix_brief_lines_page", "owner_id", "issue_id", "position"),
        UniqueConstraint("owner_id", "edition_id", name="uq_brief_edition"),
    )
    issue_id: Mapped[str] = mapped_column(ForeignKey("brief_issues.id", ondelete="CASCADE"))
    position: Mapped[int]
    kind: Mapped[str] = mapped_column(String(12))
    edition_id: Mapped[str | None] = mapped_column(
        ForeignKey("library_versions.id", ondelete="SET NULL")
    )
    event_id: Mapped[str | None] = mapped_column(ForeignKey("project_events.id", ondelete="SET NULL"))


class PairGrant(Owned, Base):
    __tablename__ = "phone_pair_grants"
    __table_args__ = (UniqueConstraint("owner_id", name="uq_phone_grant"),)
    label: Mapped[str] = mapped_column(String(30))
    proof: Mapped[str | None] = mapped_column(String(64))
    sealed: Mapped[str] = mapped_column(Text)
    public_key: Mapped[str] = mapped_column(String(87))
    expires_at: Mapped[int] = mapped_column(BigInteger)
    failures: Mapped[int] = mapped_column(default=0)


class Phone(Owned, Base):
    __tablename__ = "phone_devices"
    __table_args__ = (Index("ix_phone_owner", "owner_id", "expires_at"),)
    label: Mapped[str] = mapped_column(String(30))
    sealed: Mapped[str | None] = mapped_column(Text)
    expires_at: Mapped[int] = mapped_column(BigInteger)
    revoked_at: Mapped[int | None] = mapped_column(BigInteger)
