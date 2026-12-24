"""Contracts for scoped project hand-offs. The browser never supplies a path or project facts."""

from typing import Annotated, Literal

from pydantic import Field, StrictBool, StringConstraints, model_validator

from app.schemas.contracts import Model
from app.schemas.library import Consent, Decision, Identifier, Label, Progress, ProgressField

Key = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
Text = Annotated[str, StringConstraints(max_length=800, pattern=r"^[^\x00-\x1f]*$")]
SourceProblem = Literal["index_off", "index_busy", "unavailable", "scope_only", "partial", "no_index"]
Problem = Literal[
    "changed",
    "unavailable",
    "wrong_project",
    "invalid_text",
    "conflict",
    "stale",
    "no_fields",
    "unsafe_file",
    "too_large",
    "sensitive",
    "invalid_path",
    "unreadable",
]
Mode = Literal["current", "example"]
Status = Literal["candidate", "hidden", "active", "paused", "completed"]
Flow = Literal["doing", "checking", "failed", "accepted", "unknown"]


class Counts(Model):
    engine: Label
    sessions: int = Field(ge=0, le=10000, strict=True)
    direct: int = Field(ge=0, le=10000, strict=True)

    @model_validator(mode="after")
    def valid_count(self):
        if self.direct > self.sessions:
            raise ValueError("bad counts")
        return self


class Activity(Model):
    workspace_match: StrictBool = False
    runners: list[Counts] = Field(default_factory=list, max_length=20)
    notices: list[SourceProblem] = Field(default_factory=list, max_length=6)


class Scope(Model):
    """A trusted, local source supplies these stable opaque IDs, independently of session IDs."""

    mode: Mode
    workspace: Key
    product: Key
    name: Label


class Facts(Model):
    direction: Text = ""
    last: Text = ""
    updated: str = Field(default="", pattern=r"^(\d{4}-\d{2}-\d{2})?$")
    phase: str = Field(default="", max_length=26, pattern=r"^(阶段\d+(?:-\d+)?|完成)?$")
    recorded_phase: str = Field(default="", max_length=26, pattern=r"^(阶段\d+(?:-\d+)?)?$")
    accepted: str = Field(default="", max_length=26, pattern=r"^(阶段\d+(?:-\d+)?)?$")
    accepted_on: str = Field(default="", pattern=r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2})?$")
    state: Flow = "unknown"
    progress: Progress
    origins: dict[ProgressField, Label] = Field(default_factory=dict)
    conflicts: list[ProgressField] = Field(default_factory=list)
    clock: int = Field(ge=0, strict=True)


class Capture(Model):
    scope: Scope
    facts: Facts
    activity: Activity


class Difference(Model):
    id: Identifier
    field: ProgressField
    before: Text | None
    proposed: Text | None
    evidence: Label
    changed: StrictBool


class Event(Model):
    time: int
    action: str
    fields: list[ProgressField]
    before: Progress
    after: Progress


class WorkspaceCard(Model):
    id: Identifier
    version: int
    mode: Mode
    name: Label
    status: Status
    observed_at: int
    error: Problem | None = None
    facts: Facts
    activity: Activity
    saved: Progress
    pending: list[Difference]
    dismissed: list[ProgressField]
    history: list[Event]


class SamplePoint(Model):
    question: Label
    answer: Text
    quote: Text
    ref: Label


class Board(Model):
    mode: Mode
    cards: list[WorkspaceCard]
    warning: Problem | None = None
    scenario: Literal["start", "change", "conflict"] = "start"
    examples: list[SamplePoint] = Field(default_factory=list)
    model: str = ""


class Refresh(Consent):
    mode: Mode


class Scenario(Consent):
    example: Literal["start", "change", "conflict"]
    version: int = Field(strict=True, ge=0)


class Choice(Decision):
    id: Identifier
    action: Literal["follow", "hide", "restore", "pause", "resume", "reopen"]


class FieldSelection(Decision):
    id: Identifier
    action: Literal["accept", "ignore"]
    changes: list[Identifier] = Field(min_length=1, max_length=4)

    @model_validator(mode="after")
    def unique(self):
        if len(set(self.changes)) != len(self.changes):
            raise ValueError("duplicate change")
        return self


class Ask(Model):
    id: Identifier
    version: int = Field(ge=1, strict=True)
    question: str = Field(min_length=1, max_length=300, pattern=r"^[^\x00-\x1f]+$")


class Reply(Model):
    answer: str
    evidence: Label
