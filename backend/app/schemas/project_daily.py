"""Desktop-only project check preferences and the last observed source metadata."""

from typing import Annotated, Literal

from pydantic import ConfigDict, Field, StrictInt

from app.schemas.collection import WallTime
from app.schemas.contracts import Model
from app.schemas.library import Decision, Identifier, Version

Timestamp = Annotated[StrictInt, Field(ge=0)]


class ProjectDailySchedule(Decision):
    # Explicit null switches to manual. Omission must never silently stop an existing plan.
    model_config = ConfigDict(str_strip_whitespace=False)
    at: WallTime | None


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
