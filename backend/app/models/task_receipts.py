"""Owner-scoped skill reports. A task and its grant are checked by the enclosing transaction."""

from typing import Any

from sqlalchemy import JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.library import Mutable, Owned
from app.models.tables import Base


class TaskReceipt(Owned, Mutable, Base):
    __tablename__ = "skill_receipts"
    __table_args__ = (UniqueConstraint("owner_id", "task_id", "part", name="uq_skill_receipt_part"),)

    task_id: Mapped[str] = mapped_column(String(32))
    part: Mapped[int]
    # Only the first declaration of the current batch size holds the total.
    total: Mapped[int | None]
    # A conflicting new slot can await a decision without becoming a received part.
    quote: Mapped[str | None] = mapped_column(Text)
    locator: Mapped[str | None] = mapped_column(Text)
    pending: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True))
    history: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
