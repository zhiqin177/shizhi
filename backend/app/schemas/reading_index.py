"""Additional reader views, separate from the existing project and phone contracts."""

from datetime import date
from typing import Annotated, Literal

from pydantic import Field, StrictBool, StrictInt, model_validator

from app.schemas.contracts import Model
from app.schemas.library import (
    Change,
    Consent,
    Decision,
    History,
    Identifier,
    Progress,
    ProjectCard,
    Version,
)
from app.schemas.reading import PinView
from app.schemas.reading_feed import FeedItem, Key, Limit

Revision = Annotated[StrictInt, Field(ge=0)]
Position = Annotated[StrictInt, Field(ge=0, le=10000)]


class Intro(Consent):
    intro: str = Field(max_length=500)
    project_version: Version
    intro_version: Revision


Status = Literal["working", "settled", "finished"]
Scope = Literal["progress", "due"]
ScopeVersion = Annotated[str, Field(pattern="^[0-9a-f]{64}$")]


class Follow(Decision):
    action: Literal["follow"]
    following: StrictBool


class RecordStatus(Decision):
    action: Literal["status"]
    status: Status


class ScopedChoice(Decision):
    scope: Scope
    scope_version: ScopeVersion


class ChooseSuggestion(ScopedChoice):
    action: Literal["accept", "ignore"]
    change_id: Identifier


class RecordValues(ScopedChoice):
    action: Literal["record"]
    progress: Progress

    @model_validator(mode="after")
    def one_scope(self):
        fields = self.progress.model_fields_set
        if not fields or (fields != {"due"} if self.scope == "due" else "due" in fields):
            raise ValueError("confirm progress and deadline separately")
        return self


class EditSuggestion(RecordValues):
    action: Literal["edit"]
    change_id: Identifier


ProjectDecision = Annotated[
    Follow | RecordStatus | ChooseSuggestion | RecordValues | EditSuggestion,
    Field(discriminator="action"),
]


class ReadingSummary(ProjectCard):
    following: bool
    recorded_status: Status | None
    intro: str
    intro_version: Revision


class Portfolio(Model):
    schema_version: Literal["reading.projects.v1"] = "reading.projects.v1"
    today: date
    projects: list[ReadingSummary]


class ReadingTimeline(Model):
    schema_version: Literal["reading.timeline.v1"] = "reading.timeline.v1"
    project: ReadingSummary
    changes: list[Change]
    scope_versions: dict[Scope, ScopeVersion]
    events: list[History]
    next_before: Identifier | None


class Mark(Consent):
    key: Key
    source_version: Version
    # Basis points of scroll progress, not a character offset in the document.
    position: Position = 0
    visit_version: Revision


class Seen(Model):
    id: Identifier
    version: Version
    item: FeedItem
    position: Position
    changed: bool
    updated_at: int


class Footprints(Model):
    schema_version: Literal["reading.history.v1"] = "reading.history.v1"
    items: list[Seen]
    next_before: Identifier | None


class ReadingPage(Model):
    before: Identifier | None = None
    limit: Limit = 20


class ReadingLocationQuery(Model):
    key: Key
    source_version: Version | None = None


class ReadingLocation(Model):
    """The progress and the exact bookmark are independent, including after revision."""

    schema_version: Literal["reading.location.v1"] = "reading.location.v1"
    key: Key
    source_version: Version
    visit_id: Identifier | None
    visit_version: Revision
    visit_changed: bool
    position: Position
    previous_id: Identifier | None
    previous_version: Version | None
    place_changed: bool
    pin: PinView | None
