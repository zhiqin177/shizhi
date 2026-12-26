"""Advisory model preferences only. Never used as a dispatch grant."""

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.tables import Base


class ModelChoice(Base):
    __tablename__ = "model_choices"
    owner_id: Mapped[str] = mapped_column(String(48), primary_key=True)
    task: Mapped[str] = mapped_column(String(16), primary_key=True)
    choice: Mapped[str] = mapped_column(String(24))
    version: Mapped[int]
    binding: Mapped[str] = mapped_column(String(64))
