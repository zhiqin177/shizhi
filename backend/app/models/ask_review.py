"""One durable reservation per reviewed preview. No question, source or model text."""

from sqlalchemy import CheckConstraint, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.library import Owned
from app.models.tables import Base


class AskReview(Owned, Base):
    __tablename__ = "ask_reviews"
    __table_args__ = (
        UniqueConstraint("owner_id", "request_id", name="uq_ask_request"),
        UniqueConstraint("owner_id", "anchor", name="uq_ask_anchor"),
        UniqueConstraint("owner_id", "binding", name="uq_ask_binding"),
        CheckConstraint("status IN ('pending','done','unavailable','cancelled')", name="ck_ask_status"),
    )
    request_id: Mapped[str] = mapped_column(String(32))
    instance: Mapped[str] = mapped_column(String(32))
    anchor: Mapped[str] = mapped_column(String(64))
    binding: Mapped[str] = mapped_column(String(64))
    fingerprint: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16))
    decision: Mapped[str] = mapped_column(String(16))
    indices: Mapped[str] = mapped_column(String(6))
