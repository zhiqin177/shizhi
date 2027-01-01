"""Owned rows for the local library. Identifiers never confer permission."""

import time
import uuid
from typing import Any

from sqlalchemy import JSON, BigInteger, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.tables import Base


def uid() -> str:
    return uuid.uuid4().hex


def now_ms() -> int:
    return time.time_ns() // 1_000_000


class Owned:
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    owner_id: Mapped[str] = mapped_column(String(48), nullable=False)
    created_at: Mapped[int] = mapped_column(BigInteger, default=now_ms)


class Mutable:
    version: Mapped[int] = mapped_column(default=1)
    updated_at: Mapped[int] = mapped_column(BigInteger, default=now_ms)

    def touch(self):
        self.version += 1
        self.updated_at = now_ms()


class Project(Owned, Mutable, Base):
    __tablename__ = "projects"
    __table_args__ = (Index("ix_projects_owner_state", "owner_id", "state"),)
    name: Mapped[str] = mapped_column(String(100))
    state: Mapped[str] = mapped_column(String(16), default="candidate")
    stage: Mapped[str] = mapped_column(String(140), default="")
    next_step: Mapped[str] = mapped_column(String(800), default="")
    due: Mapped[str | None] = mapped_column(String(10))
    risk: Mapped[str] = mapped_column(String(500), default="")
    hint_key: Mapped[str | None] = mapped_column(String(64))
    provenance: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class AppDiscovery(Base):
    """One local installation snapshot per owner. No paths or message data."""

    __tablename__ = "app_discovery"
    owner_id: Mapped[str] = mapped_column(String(48), primary_key=True)
    version: Mapped[int] = mapped_column(default=1)
    scanned_at: Mapped[int] = mapped_column(BigInteger, default=0)
    apps: Mapped[dict[str, str | dict[str, str]]] = mapped_column(JSON, default=dict)
    scan_enabled: Mapped[bool] = mapped_column(default=False)
    scan_locations: Mapped[list[str]] = mapped_column(JSON, default=list)
    partial: Mapped[bool] = mapped_column(default=False)
    dismissed: Mapped[bool] = mapped_column(default=False)


class Source(Owned, Mutable, Base):
    __tablename__ = "sources"
    __table_args__ = (
        UniqueConstraint("owner_id", "identity", name="uq_source_identity"),
        Index("ix_sources_next_collection", "next_collection_at"),
    )
    kind: Mapped[str] = mapped_column(String(24))
    identity: Mapped[str] = mapped_column(String(64))
    app_key: Mapped[str | None] = mapped_column(String(48))
    label: Mapped[str] = mapped_column(String(150))
    location: Mapped[str] = mapped_column(Text, default="")
    project_id: Mapped[str | None] = mapped_column(ForeignKey("projects.id"))
    enabled: Mapped[bool] = mapped_column(default=False)
    automatic: Mapped[bool] = mapped_column(default=False)
    # SQL NULL is the original automatic switch. A saved plan always has an explicit mode.
    collection_schedule: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True))
    next_collection_at: Mapped[int | None] = mapped_column(BigInteger)
    last_attempt: Mapped[int | None] = mapped_column(BigInteger)
    last_success: Mapped[int | None] = mapped_column(BigInteger)
    checkpoint: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class SyncRun(Owned, Base):
    __tablename__ = "sync_runs"
    __table_args__ = (Index("ix_runs_source_time", "owner_id", "source_id", "created_at"),)
    source_id: Mapped[str] = mapped_column(ForeignKey("sources.id"))
    source_version: Mapped[int]
    scheduled_for: Mapped[int | None] = mapped_column(BigInteger)
    intake_window: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True))
    intake_cursor: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True), deferred=True)
    state: Mapped[str] = mapped_column(String(20), default="queued")
    started_at: Mapped[int | None] = mapped_column(BigInteger)
    finished_at: Mapped[int | None] = mapped_column(BigInteger)
    stats: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    reason: Mapped[str] = mapped_column(String(80), default="")


class Entry(Owned, Mutable, Base):
    __tablename__ = "library_entries"
    __table_args__ = (
        Index("ix_library_owner_time", "owner_id", "updated_at"),
        Index("ix_library_digest", "owner_id", "digest"),
    )
    category: Mapped[str] = mapped_column(String(24))
    title: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text, default="")
    digest: Mapped[str] = mapped_column(String(64))
    missing: Mapped[str] = mapped_column(String(80), default="")
    tags: Mapped[list[str]] = mapped_column(JSON, default=list)
    edits: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    favorite: Mapped[bool] = mapped_column(default=False)
    published_at: Mapped[int] = mapped_column(BigInteger)
    group_id: Mapped[str | None] = mapped_column(String(32))


class Origin(Owned, Base):
    __tablename__ = "library_origins"
    __table_args__ = (
        UniqueConstraint("owner_id", "fingerprint", name="uq_origin_key"),
        Index("ix_origins_entry", "owner_id", "entry_id"),
    )
    entry_id: Mapped[str] = mapped_column(ForeignKey("library_entries.id", ondelete="CASCADE"))
    source_id: Mapped[str | None] = mapped_column(ForeignKey("sources.id"))
    kind: Mapped[str] = mapped_column(String(24))
    fingerprint: Mapped[str] = mapped_column(String(64))
    locator: Mapped[str] = mapped_column(String(200))
    observed_at: Mapped[int] = mapped_column(BigInteger)
    digest: Mapped[str] = mapped_column(String(64))
    size: Mapped[int] = mapped_column(default=0)


class Edition(Owned, Base):
    __tablename__ = "library_versions"
    __table_args__ = (Index("ix_versions_entry", "owner_id", "entry_id"),)
    entry_id: Mapped[str] = mapped_column(ForeignKey("library_entries.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(300))
    category: Mapped[str] = mapped_column(String(24))
    body: Mapped[str] = mapped_column(Text)
    digest: Mapped[str] = mapped_column(String(64))
    reason: Mapped[str] = mapped_column(String(24))
    observed_at: Mapped[int] = mapped_column(BigInteger)


class Suppression(Owned, Base):
    __tablename__ = "library_suppressions"
    __table_args__ = (UniqueConstraint("owner_id", "fingerprint", name="uq_suppression"),)
    fingerprint: Mapped[str] = mapped_column(String(64))


class ProjectLink(Owned, Base):
    __tablename__ = "project_links"
    __table_args__ = (UniqueConstraint("owner_id", "entry_id", "project_id", name="uq_project_link"),)
    entry_id: Mapped[str] = mapped_column(ForeignKey("library_entries.id", ondelete="CASCADE"))
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))


class Proposal(Owned, Mutable, Base):
    __tablename__ = "progress_proposals"
    __table_args__ = (Index("ix_proposals_project", "owner_id", "project_id", "state"),)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    state: Mapped[str] = mapped_column(String(20), default="pending")
    digest: Mapped[str] = mapped_column(String(64))
    fields: Mapped[dict[str, Any]] = mapped_column(JSON)
    evidence: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    effective_at: Mapped[int] = mapped_column(BigInteger)


class ProjectEvent(Owned, Base):
    __tablename__ = "project_events"
    __table_args__ = (Index("ix_events_project_time", "owner_id", "project_id", "created_at"),)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    action: Mapped[str] = mapped_column(String(32))
    previous: Mapped[dict[str, Any]] = mapped_column(JSON)
    current: Mapped[dict[str, Any]] = mapped_column(JSON)
    evidence: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    proposal_id: Mapped[str | None] = mapped_column(ForeignKey("progress_proposals.id"))
