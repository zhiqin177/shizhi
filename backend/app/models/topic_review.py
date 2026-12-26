"""One durable retrieval decision per immutable report and project association."""

from sqlalchemy import CheckConstraint, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.library import Owned
from app.models.tables import Base


class TopicReview(Owned, Base):
    """Store identifiers and decision fingerprints, never the report or model text."""

    __tablename__ = "topic_reviews"
    __table_args__ = (
        UniqueConstraint("owner_id", "request_id", name="uq_topic_review_request"),
        UniqueConstraint(
            "owner_id",
            "project_id",
            "project_version",
            "entry_id",
            "entry_version",
            "edition_id",
            "link_id",
            name="uq_topic_review_revision",
        ),
        CheckConstraint(
            "status IN ('pending', 'accepted', 'rejected', 'unavailable', 'cancelled')",
            name="ck_topic_review_status",
        ),
        CheckConstraint("length(request_id) BETWEEN 1 AND 64", name="ck_topic_review_request"),
        CheckConstraint(
            "length(binding) = 64 AND length(fingerprint) = 64", name="ck_topic_review_hashes"
        ),
        CheckConstraint("project_version > 0 AND entry_version > 0", name="ck_topic_review_versions"),
    )
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    project_version: Mapped[int]
    entry_id: Mapped[str] = mapped_column(
        ForeignKey("library_entries.id", ondelete="CASCADE"), index=True
    )
    entry_version: Mapped[int]
    # Keep the original association identifiers if an entry is unlinked or reissued.
    # Removing a link must not make its dispatch request id available for reuse.
    edition_id: Mapped[str] = mapped_column(String(32))
    link_id: Mapped[str] = mapped_column(String(32))
    binding: Mapped[str] = mapped_column(String(64))
    request_id: Mapped[str] = mapped_column(String(64))
    instance: Mapped[str] = mapped_column(String(32))
    fingerprint: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(24))


class TopicReviewMode(Base):
    """Use verified evidence for this project even after its last reviewed report is deleted."""

    __tablename__ = "topic_review_modes"
    owner_id: Mapped[str] = mapped_column(String(48), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True
    )
