"""An application can have a schedule before the user grants any access."""

from sqlalchemy import JSON, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.library import Mutable, Owned
from app.models.tables import Base


class AppProfile(Owned, Mutable, Base):
    __tablename__ = "app_profiles"
    __table_args__ = (
        UniqueConstraint("owner_id", "normalized_name", name="uq_app_profile_name"),
        UniqueConstraint("owner_id", "app", name="uq_app_profile_app"),
        UniqueConstraint("source_id", name="uq_app_profile_source"),
    )
    app: Mapped[str | None] = mapped_column(String(48))
    name: Mapped[str] = mapped_column(String(32))
    normalized_name: Mapped[str] = mapped_column(String(160))
    purpose: Mapped[str] = mapped_column(String(16))
    schedule: Mapped[dict] = mapped_column(JSON)
    source_id: Mapped[str | None] = mapped_column(ForeignKey("sources.id"))
