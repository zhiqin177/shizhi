"""A durable, purely local acknowledgement and optional awaiting-review fragments."""

from sqlalchemy import BigInteger, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.library import Owned
from app.models.tables import Base


class LocalDelivery(Owned, Base):
    __tablename__ = "skill_local_deliveries"
    __table_args__ = (UniqueConstraint("owner_id", "task_id", name="uq_local_delivery"),)
    task_id: Mapped[str] = mapped_column(ForeignKey("skill_tasks.id", ondelete="CASCADE"))
    binding: Mapped[str] = mapped_column(String(64))
    acknowledged_at: Mapped[int | None] = mapped_column(BigInteger)


class LocalFragment(Owned, Base):
    __tablename__ = "skill_local_fragments"
    __table_args__ = (
        UniqueConstraint("owner_id", "delivery_id", "binding", name="uq_local_fragment"),
        Index("ix_local_fragments", "owner_id", "delivery_id", "created_at", "id"),
    )
    delivery_id: Mapped[str] = mapped_column(
        ForeignKey("skill_local_deliveries.id", ondelete="CASCADE")
    )
    binding: Mapped[str] = mapped_column(String(64))
    body: Mapped[str | None] = mapped_column(Text)
    discarded_at: Mapped[int | None] = mapped_column(BigInteger)
