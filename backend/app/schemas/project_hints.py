"""Ephemeral project suggestions. A reference here is not authority to open a folder."""

from typing import Annotated, Literal, Self

from pydantic import Field, StrictInt, StringConstraints, model_validator

from app.schemas.contracts import Model
from app.schemas.library import ConnectionResult, Consent, Decision, Identifier, Label, Version

Key = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{43}$")]
Stamp = Annotated[StrictInt, Field(ge=0)]


class ProjectAppRef(Model):
    source_id: Identifier
    version: Version


class RecognizeProjects(Consent):
    scope: Literal["selected_projects_once"]
    sources: list[ProjectAppRef] = Field(min_length=1, max_length=12)

    @model_validator(mode="after")
    def distinct(self) -> Self:
        if len({item.source_id for item in self.sources}) != len(self.sources):
            raise ValueError("select each application once")
        return self


class ProjectProvider(ProjectAppRef):
    app: str
    label: Label
    status: Literal["found", "empty", "unsupported", "partial", "unavailable"]


class ProjectHint(ProjectAppRef):
    id: Key
    app: str
    app_label: Label
    label: str
    evidence: Literal["workspace", "registered"]
    latest_at: Stamp | None


class ProjectHintGroup(Model):
    name: Label
    latest_at: Stamp | None
    items: list[ProjectHint] = Field(min_length=1)


class ProjectHints(Model):
    schema_version: Literal["project.hints.v1"] = "project.hints.v1"
    groups: list[ProjectHintGroup]
    providers: list[ProjectProvider]
    partial: bool
    matched_count: int = Field(ge=0)
    omitted_count: int = Field(ge=0)
    selection_limit: Literal[128] = 128


class ProjectConnection(ConnectionResult):
    projects: ProjectHints


class SelectedHints(ProjectAppRef):
    # A single reference per app keeps 128 full-width digests under the existing HTTP cap.
    ids: list[Key] = Field(min_length=1, max_length=128)


class SelectedProjects(Consent):
    selected: list[SelectedHints] = Field(min_length=1, max_length=12)

    @model_validator(mode="after")
    def distinct(self) -> Self:
        if len({item.source_id for item in self.selected}) != len(self.selected):
            raise ValueError("select each application once")
        keys = [key for app in self.selected for key in app.ids]
        if len(keys) > 128 or len(set(keys)) != len(keys):
            raise ValueError("select each result once")
        return self


class ProjectMatchRequest(SelectedProjects, Decision):
    pass


class ProjectContentsRequest(SelectedProjects):
    scope: Literal["inspect_contents_once"]

    @model_validator(mode="after")
    def one_workspace(self) -> Self:
        if len(self.selected) != 1 or len(self.selected[0].ids) != 1:
            raise ValueError("select a single workspace")
        return self


class ProjectImportRequest(SelectedProjects):
    scope: Literal["follow_selected_once", "follow_separately_once", "save_candidate_once"]

    @model_validator(mode="after")
    def individual(self) -> Self:
        if self.scope != "follow_selected_once" and (
            len(self.selected) != 1 or len(self.selected[0].ids) != 1
        ):
            raise ValueError("review each project separately")
        return self


class ProjectImportResult(Model):
    hint_ids: list[Key] = Field(min_length=1, max_length=128)
    status: Literal[
        "added",
        "existing",
        "inactive",
        "candidate",
        "registered",
        "missing",
        "container",
        "unavailable",
        "limited",
        "weak",
        "similar",
        "ignored",
        "changed",
    ]
    project_id: Identifier | None = None

    @model_validator(mode="after")
    def bound_project(self) -> Self:
        linked = self.status in {"added", "existing", "inactive", "candidate"}
        if linked != (self.project_id is not None):
            raise ValueError("project receipt and status disagree")
        return self


class ProjectImport(Model):
    schema_version: Literal["project.import.v1"] = "project.import.v1"
    results: list[ProjectImportResult] = Field(min_length=1, max_length=128)


class ProjectMatch(Model):
    entry_id: Identifier
    hint_ids: list[Key] = Field(min_length=1)
    review: Literal["eligible", "individual", "linked", "unavailable"]


class ProjectMatches(Model):
    root_id: Identifier
    version: Version
    matches: list[ProjectMatch]
    unmatched: list[Key]
