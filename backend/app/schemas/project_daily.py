"""Desktop-only project check preferences and the last observed source metadata."""

from typing import Annotated, Literal

from pydantic import ConfigDict, Field, StrictInt, field_validator

from app.schemas.collection import WallTime
from app.schemas.contracts import Model
from app.schemas.library import Consent, Decision, Identifier, Version

Timestamp = Annotated[StrictInt, Field(ge=0)]


class ProjectDailySchedule(Decision):
    # Explicit null switches to manual. Omission must never silently stop an existing plan.
    model_config = ConfigDict(str_strip_whitespace=False)
    at: WallTime | None


class WorkspaceTiming(Model):
    model_config = ConfigDict(str_strip_whitespace=False)
    id: Identifier
    version: Version
    # Only a prior 30-minute setting needs this extra option for undo.
    at: WallTime | Literal["interval"] | None


class WorkspaceSchedules(Consent):
    schema_version: Literal["project.schedules.v1"]
    items: list[WorkspaceTiming] = Field(min_length=1, max_length=12)

    @field_validator("items")
    @classmethod
    def distinct(cls, items):
        if len({item.id for item in items}) != len(items):
            raise ValueError("select each workspace once")
        return items


class ProjectSourceActivity(Model):
    project_id: Identifier
    activity: Literal["changed", "unchanged", "unknown", "missing"]
    latest_at: Timestamp | None


class ProjectDailyRoot(Model):
    id: Identifier
    version: Version
    mode: Literal["manual", "interval", "daily"]
    at: WallTime | None
    checked_at: Timestamp
    attempted_at: Timestamp
    next_check: Timestamp | None
    issue: str | None
    pending_count: int = Field(ge=0)
    activities: list[ProjectSourceActivity]


class ProjectDailyStatus(Model):
    roots: list[ProjectDailyRoot]
    new_entry_ids: list[Identifier]


# The legacy index already exposes components called Schedule and Root in OpenAPI.
Schedule = ProjectDailySchedule
Status = ProjectDailyStatus
