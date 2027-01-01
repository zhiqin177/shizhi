"""Validated wire contracts, including the actions that require real human intent."""

from datetime import date
from typing import Annotated, Literal, Self

from pydantic import (
    Field,
    StrictBool,
    StrictInt,
    StringConstraints,
    field_validator,
    model_serializer,
    model_validator,
)

from app.schemas.collection import Plan
from app.schemas.contracts import Model
from app.schemas.intake import IntakeChoice, IntakeReceipt

Identifier = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")]
Label = Annotated[str, StringConstraints(min_length=1, max_length=100, pattern=r"^[^\x00-\x1f]+$")]
Tag = Annotated[str, StringConstraints(min_length=1, max_length=32, pattern=r"^[^\x00-\x1f,，]+$")]
ReportKind = Literal["competitor", "investigation", "report"]
EntryKind = Literal["question", "competitor", "investigation", "report"]
StandardSource = Literal[
    "orca",
    "grok",
    "orca_export",
    "grok_export",
    "reports",
    "progress_file",
    "progress_drop",
    "grok_daily",
    "grok_folder",
    "grok_file",
]
NativeHistory = Literal[
    "codex_history",
    "claude_history",
    "deepseek_history",
    "workbuddy_history",
    "qwen_history",
    "gemini_history",
]
SourceKind = StandardSource | NativeHistory | Literal["ai_file", "ai_folder"]
OriginKind = Literal[
    "orca",
    "grok",
    "manual",
    "reports",
    "grok_daily",
    "codex",
    "claude",
    "deepseek",
    "workbuddy",
    "qwen",
    "gemini",
    "ai",
]
Phase = Literal["candidate", "active", "paused", "completed"]
Version = Annotated[StrictInt, Field(ge=1)]
ProgressField = Literal["stage", "next_step", "due", "risk"]


class Consent(Model):
    confirm: Literal[True]

    @field_validator("confirm", mode="before")
    @classmethod
    def require_literal(cls, value):
        if value is not True:
            raise ValueError("confirmation required")
        return True


class Decision(Consent):
    version: Version


class SyncDecision(Decision):
    window: IntakeChoice | None = None

    @field_validator("window", mode="before")
    @classmethod
    def no_null_selection(cls, value):
        if value is None:
            raise ValueError("choose a window or omit the field")
        return value


ScanLocation = Literal["system", "personal", "commands"]


class ScanPermission(Decision):
    enabled: StrictBool
    locations: list[ScanLocation] = Field(min_length=1, max_length=3)

    @field_validator("locations")
    @classmethod
    def no_duplicate_locations(cls, values):
        if len(set(values)) != len(values):
            raise ValueError("choose each location once")
        return values


class SourceTiming(Model):
    automatic: StrictBool = False
    schedule: Plan | None = None

    @model_validator(mode="after")
    def exact_timing(self) -> Self:
        if self.schedule is not None:
            recurring = self.schedule.mode != "manual"
            if "automatic" in self.model_fields_set and self.automatic != recurring:
                raise ValueError("schedule conflicts with automatic switch")
            self.automatic = recurring
        return self


class SourceCreate(Consent, SourceTiming):
    kind: StandardSource
    location: str = Field(default="", max_length=1024)
    project_id: Identifier | None = None

    @model_validator(mode="after")
    def exact_scope(self) -> Self:
        if (self.kind in ("orca", "grok", "grok_daily")) == bool(self.location):
            raise ValueError("exact scope required")
        if self.kind.startswith("progress") != bool(self.project_id):
            raise ValueError("a project must be selected separately")
        return self


class SourceChoice(Decision, SourceTiming):
    enabled: StrictBool

    @model_validator(mode="after")
    def validate_switches(self):
        if self.automatic and not self.enabled:
            raise ValueError("paused sources cannot run")
        return self


class PickRequest(Model):
    kind: Literal[
        "ai_file",
        "ai_folder",
        "reports",
        "progress_file",
        "progress_drop",
        "orca_export",
        "grok_export",
        "grok_folder",
        "grok_file",
    ]


class PickResult(Model):
    location: str


class Counts(Model):
    checked: int = 0
    added: int = 0
    updated: int = 0
    duplicates: int = 0
    filtered: int = 0
    missing: int = 0
    removed: int = 0
    ignored: int = 0
    failed: int = 0
    issues: list[str] = Field(default_factory=list)


class RunView(Model):
    id: Identifier
    source_id: Identifier
    state: Literal["queued", "running", "done", "partial", "failed", "interrupted", "paused"]
    created_at: int
    started_at: int | None
    finished_at: int | None
    stats: Counts
    reason: str
    message: str
    window: IntakeReceipt | None = None

    @model_serializer(mode="wrap")
    def wire(self, handler):
        data = handler(self)
        if self.window is None:
            data.pop("window", None)
        return data


class Collected(Model):
    total: int = Field(ge=0)
    answered: int = Field(ge=0)


class SourceView(Model):
    id: Identifier
    managed_by_profile: bool = False
    profile_access: Literal["granted", "revoked"] | None = None
    app_key: str | None = None
    kind: SourceKind
    label: str
    location: str
    project_id: Identifier | None
    version: Version
    enabled: bool
    automatic: bool
    schedule: Plan | None = None
    next_collection_at: int | None = None
    last_attempt: int | None
    last_success: int | None
    recent: RunView | None
    collected: Collected | None = None


class Upload(Consent):
    filename: str = Field(min_length=1, max_length=160)
    content: str = Field(min_length=4, max_length=7_000_000)
    category: ReportKind | None = None


class LibraryEdit(Decision):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    body: str | None = Field(default=None, max_length=120000)
    category: ReportKind | None = None
    tags: list[Tag] | None = Field(default=None, max_length=16)
    favorite: StrictBool | None = None


class Link(Decision):
    project_id: Identifier
    linked: StrictBool


class Group(Decision):
    other_id: Identifier | None = None
    other_version: Version | None = None

    @model_validator(mode="after")
    def validate_other(self):
        if bool(self.other_id) != bool(self.other_version):
            raise ValueError("missing other version")
        return self


class Trace(Model):
    """Collection history, including copies which may now describe older text."""

    source: OriginKind
    locator: str
    observed_at: int
    size: int


class FieldEvidence(Model):
    kind: Literal["original", "manual", "missing", "unknown"]
    edition_id: Identifier | None


class SourceEvidence(Trace):
    # Content agreement with a retained source, not attribution of a past delivery.
    relation: Literal["supports", "historical", "unknown"]


class EntryEvidence(Model):
    id: Identifier
    version: Version
    edition_id: Identifier | None
    title: FieldEvidence
    body: FieldEvidence
    sources: list[SourceEvidence]


class Revision(Model):
    id: Identifier
    title: str
    category: EntryKind
    observed_at: int
    reason: str
    created_at: int


class RevisionBody(Revision):
    body: Annotated[str, StringConstraints(strip_whitespace=False)]


class Card(Model):
    id: Identifier
    version: Version
    category: EntryKind
    title: str
    excerpt: str
    missing: str
    tags: list[str]
    favorite: bool
    corrected: bool
    published_at: int
    updated_at: int
    created_at: int
    sources: list[Trace]
    project_ids: list[Identifier]
    group_id: Identifier | None
    related: list[Identifier]


class Detail(Card):
    body: Annotated[str, StringConstraints(strip_whitespace=False)]
    versions: list[Revision]
    has_earlier: bool = Field(default=False, exclude_if=lambda value: not value)


class RevisionPage(Model):
    id: Identifier
    version: Version
    versions: list[Revision] = Field(max_length=100)
    has_earlier: bool


class LibraryPage(Model):
    items: list[Card]
    total: int
    offset: int
    available_tags: list[str]


class UploadResult(Model):
    action: Literal["added", "updated", "duplicates", "removed", "ignored"]
    entry: Detail | None


class Deleted(Model):
    removed: Literal[True] = True


class Progress(Model):
    stage: str = Field(default="", max_length=140)
    next_step: str = Field(default="", max_length=800)
    due: date | None = None
    risk: str = Field(default="", max_length=500)

    @field_validator("due", mode="before")
    @classmethod
    def calendar_date(cls, value):
        if value is not None and not isinstance(value, date):
            if not isinstance(value, str) or len(value) != 10 or value[4] != "-" or value[7] != "-":
                raise ValueError("ISO calendar date required")
        return value


class ProjectCreate(Consent, Progress):
    name: Label
    follow: StrictBool = False
    verify_folder: StrictBool = False


class ProjectEdit(Decision):
    name: Label | None = None
    state: Literal["active", "paused", "completed"] | None = None
    progress: Progress | None = None


class Snapshot(Progress):
    name: Label
    state: Phase


class Evidence(Model):
    source_id: Identifier | None = None
    kind: Literal["manual", "progress_file", "progress_drop"]
    label: str
    observed_at: int


class History(Model):
    id: Identifier
    action: str
    created_at: int
    previous: Snapshot | None
    current: Snapshot
    evidence: list[Evidence]


class Change(Model):
    id: Identifier
    project_id: Identifier
    version: Version
    state: Literal["pending", "accepted", "edited", "ignored", "superseded"]
    fields: dict[ProgressField, str | None]
    effective_at: int
    evidence: list[Evidence]


class Review(Decision):
    project_version: Version
    action: Literal["accept", "edit", "ignore"]
    progress: Progress | None = None

    @model_validator(mode="after")
    def validate_action(self):
        if (self.action == "edit") != (self.progress is not None):
            raise ValueError("edit requires explicit values")
        if self.progress and not self.progress.model_fields_set:
            raise ValueError("empty edit")
        return self


class FolderCheck(Model):
    state: Literal["verified", "candidate", "legacy"]
    verified_at: int | None


class ProjectCard(Snapshot):
    folder_check: FolderCheck | None = Field(default=None, exclude_if=lambda value: value is None)
    id: Identifier
    version: Version
    created_at: int
    updated_at: int
    bucket: Literal["overdue", "today", "upcoming", "later", "undated"] | None
    pending: int
    linked: int
    provenance: dict[ProgressField, list[Evidence]]


class ProjectDetail(ProjectCard):
    changes: list[Change]
    events: list[History]


class ProjectList(Model):
    projects: list[ProjectCard]
    today: date
    horizon_days: int


class Workspace(Model):
    demonstration: bool
    first_use: bool | None = None
    discovery_count: int | None = None
    discovery_prompt: Version | None = None
    discovery_enabled: bool | None = None


class Candidate(Model):
    key: str
    title: str
    icon: str | None = Field(default=None, max_length=45000)
    native: NativeHistory | Literal["orca", "grok_daily"] | None
    scope: str


class DiscoveryView(Model):
    version: Version
    scan_enabled: bool
    scan_locations: list[ScanLocation]
    scanned_at: int
    partial: bool
    dismissed: bool
    apps: list[Candidate]


class AppChoice(Model):
    schedule: Plan | None = None
    app: str = Field(pattern=r"^[a-z][a-z0-9_]{0,47}$")
    mode: Literal["native", "ai_file", "ai_folder"]
    location: str = Field(default="", max_length=1024)
    name: str = Field(default="", max_length=36)

    @model_validator(mode="after")
    def exact(self) -> Self:
        if (self.mode == "native") == bool(self.location) or (self.app == "other") != bool(self.name):
            raise ValueError("exact installation or file required")
        return self


class ConnectApps(SyncDecision):
    recognize_projects: StrictBool = False
    run_once: StrictBool = False
    choices: list[AppChoice] = Field(min_length=1, max_length=12)
    automatic: StrictBool | None = None

    @model_validator(mode="after")
    def distinct_apps(self) -> Self:
        if self.recognize_projects and (
            not self.run_once or any(choice.mode != "native" for choice in self.choices)
        ):
            raise ValueError("project recognition requires one confirmed native-app selection")
        if self.window is not None and not self.run_once:
            raise ValueError("time selection requires a single confirmed run")
        if len(set(c.app for c in self.choices)) != len(self.choices):
            raise ValueError("duplicate apps")
        if self.run_once and any(
            c.schedule is None or c.schedule.mode != "manual" for c in self.choices
        ):
            raise ValueError("one-time collection requires an explicit manual plan per source")
        if any((c.schedule is None) != (self.automatic is not None) for c in self.choices):
            raise ValueError("supply one global switch or an explicit schedule for every source")
        return self


class ConnectionResult(Model):
    sources: list[SourceView]
    version: Version
