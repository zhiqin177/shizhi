"""Optional, versioned project recognition state. Only the isolated acceptance app enables it."""

from sqlalchemy import JSON, BigInteger, String, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.models.library import Mutable, Owned


class CaptureBase(DeclarativeBase):
    pass


class WorkspaceLink(Owned, Mutable, CaptureBase):
    __tablename__ = "workspace_links_v1"
    __table_args__ = (
        UniqueConstraint("owner_id", "identity"),
        UniqueConstraint("owner_id", "project_id"),
    )
    project_id: Mapped[str] = mapped_column(String(32))
    identity: Mapped[str] = mapped_column(String(64))
    mode: Mapped[str] = mapped_column(String(16))
    scenario: Mapped[str] = mapped_column(String(16), default="start")
    hidden: Mapped[bool] = mapped_column(default=False)
    facts: Mapped[dict] = mapped_column(JSON)
    activity: Mapped[dict] = mapped_column(JSON)
    dismissed: Mapped[dict] = mapped_column(JSON, default=dict)
    observed_at: Mapped[int] = mapped_column(BigInteger)
    error: Mapped[str] = mapped_column(String(24), default="")


class ExampleRun(Owned, CaptureBase):
    __tablename__ = "workspace_example_runs_v1"
    __table_args__ = (UniqueConstraint("owner_id", "batch"),)
    batch: Mapped[str] = mapped_column(String(64))
    state: Mapped[str] = mapped_column(String(16))
    model: Mapped[str] = mapped_column(String(128), default="")
    usage: Mapped[dict] = mapped_column(JSON, default=dict)
    version: Mapped[str] = mapped_column(String(64))
    result: Mapped[list] = mapped_column(JSON, default=list)
    ended_at: Mapped[int | None] = mapped_column(BigInteger)


class PortfolioRecord(CaptureBase):
    """One recoverable local snapshot per owner. No personal library tables depend on this."""

    __tablename__ = "workspace_portfolio_v1"
    owner_id: Mapped[str] = mapped_column(String(48), primary_key=True)
    revision: Mapped[int] = mapped_column(default=0)
    snapshot: Mapped[dict | None] = mapped_column(JSON)
    selected: Mapped[list] = mapped_column(JSON, default=list)
    issue: Mapped[str] = mapped_column(String(20), default="")
    dismissed: Mapped[list] = mapped_column(JSON, default=list)
    milestones: Mapped[list] = mapped_column(JSON, default=list)
