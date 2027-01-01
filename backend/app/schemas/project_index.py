"""No browser request can name a path, mint a binding or set a project state."""

from typing import Literal, Self

from pydantic import ConfigDict, Field, StrictBool, model_validator

from app.schemas.collection import WallTime
from app.schemas.contracts import Model
from app.schemas.library import Consent, Decision, Identifier, Label, Version


class FolderPick(Consent):
    name: Label


class FolderPreview(Model):
    schema_version: Literal["project.folder.v1"] = "project.folder.v1"
    id: Identifier
    name: Label
    folder: Label
    source_count: int = Field(ge=1)
    strength: Literal["strong", "weak"]


class FolderConfirm(FolderPick):
    id: Identifier


class FolderCancel(Consent):
    id: Identifier


class FolderReleased(Model):
    discarded: bool


class Choose(Consent):
    automatic: StrictBool


class Schedule(Decision):
    automatic: StrictBool


class Review(Decision):
    action: Literal["ignore", "restore", "add", "bind"]
    entry_id: Identifier
    project_id: Identifier | None = None
    project_version: Version | None = None
    separate: StrictBool = False
    weak_confirmed: StrictBool = False

    @model_validator(mode="after")
    def target(self) -> Self:
        supplied = self.model_fields_set & {"project_id", "project_version"}
        if self.action == "bind":
            if not self.project_id or not self.project_version:
                raise ValueError("请选择要绑定的项目")
        elif supplied:
            raise ValueError("无需指定项目")
        if self.action != "add" and "separate" in self.model_fields_set:
            raise ValueError("请分别核对操作")
        return self


class Entry(Model):
    id: Identifier
    name: Label
    strength: Literal["strong", "weak"]
    signals: list[str]
    source_count: int = Field(ge=1)
    latest_at: int | None
    state: Literal["pending", "ignored", "linked", "missing"]
    project_id: Identifier | None
    possible_ids: list[Identifier]


class Root(Model):
    id: Identifier
    version: Version
    name: Label
    automatic: bool
    checked_at: int
    issue: str | None
    overlap: bool = False
    entries: list[Entry]


class Index(Model):
    roots: list[Root]


class Pending(Model):
    count: int = Field(ge=0)


class Choice(Entry):
    parent_name: Label
    batch_block: Literal["handled", "unavailable", "overlap", "weak", "similar"] | None


class ChoiceRoot(Root):
    entries: list[Choice]


class Choices(Model):
    roots: list[ChoiceRoot]


class AddCandidates(Decision):
    entry_ids: list[Identifier] = Field(min_length=1, max_length=128)

    @model_validator(mode="after")
    def distinct(self) -> Self:
        if len(set(self.entry_ids)) != len(self.entry_ids):
            raise ValueError("每个项目只可选择一次")
        return self


class FollowSelected(AddCandidates):
    """An explicit follow decision, never implied by saving candidates."""

    model_config = ConfigDict(str_strip_whitespace=False)
    follow: StrictBool
    daily_at: WallTime | None

    @model_validator(mode="after")
    def affirmative(self) -> Self:
        if not self.follow:
            raise ValueError("following needs a separate affirmative choice")
        return self
