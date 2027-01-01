"""One explicit settings operation on existing grants. No location or permission switches."""

from typing import Literal

from pydantic import Field, field_validator

from app.schemas.app_profiles import PreviewID
from app.schemas.collection import Plan
from app.schemas.contracts import Model
from app.schemas.library import Consent, Identifier, Version

Category = Literal["questions", "news", "reports", "progress"]


class ScheduleProof(Model):
    profile_id: Identifier
    version: Version
    preview_id: PreviewID | None


class SourceSchedule(Model):
    id: Identifier
    version: Version
    schedule: Plan
    proof: ScheduleProof | None = None


class ScheduleGroup(Consent):
    schema_version: Literal["source.schedules.v1"]
    category: Category
    items: list[SourceSchedule] = Field(min_length=1, max_length=128)

    @field_validator("items")
    @classmethod
    def distinct(cls, items):
        if len({item.id for item in items}) != len(items):
            raise ValueError("select each source once")
        return items


class ScheduleReceipt(Model):
    id: Identifier
    version: Version
    schedule: Plan
    next_collection_at: int | None
    profile_version: Version | None


class SavedGroup(Model):
    schema_version: Literal["source.schedules.v1"] = "source.schedules.v1"
    category: Category
    items: list[ScheduleReceipt]
