"""Only workspace metadata can enter a portfolio. No path, transcripts or commands in this API."""

from typing import Annotated, Literal

from pydantic import Field, StrictBool, StringConstraints, model_validator

from app.schemas.contracts import Model
from app.schemas.library import Consent
from app.schemas.workspace import Key

Name = Annotated[str, StringConstraints(min_length=1, max_length=120, pattern=r"^[^\x00-\x1f]+$")]
Revision = Annotated[int, Field(ge=0, strict=True)]
Condition = Literal["working", "waiting", "idle", "unknown"]
Issue = Literal["offline", "incomplete", "mismatch", "busy"]


class Group(Model):
    id: Key
    name: Name
    hidden: StrictBool = False


class Area(Model):
    id: Key
    group: Key | None = None
    name: Name
    parent: Name | None = None
    current: StrictBool = False
    archived: StrictBool = False
    hidden: StrictBool = False
    main: StrictBool = False
    folder: StrictBool = False
    condition: Condition = "unknown"
    last: int = Field(ge=0, strict=True, default=0)
    board: Literal["in-progress", "completed", "todo", "in-review", "unknown"] = "unknown"
    independent: StrictBool = False

    @property
    def title(self):
        if not self.parent:
            return self.name
        if self.main or self.parent == self.name:
            return self.parent
        if self.folder:
            return f"{self.parent}（{self.name}）"
        return f"{self.name}（{self.parent}）"


class PortfolioSnapshot(Model):
    observed: int = Field(ge=1, strict=True)
    groups: list[Group] = Field(max_length=10000)
    areas: list[Area] = Field(max_length=20000)
    activity_complete: StrictBool = True
    other_hosts: StrictBool = False

    @model_validator(mode="after")
    def consistent(self):
        groups = {g.id for g in self.groups}
        if len(groups) != len(self.groups) or len({a.id for a in self.areas}) != len(self.areas):
            raise ValueError("non-unique metadata")
        if sum(a.current for a in self.areas) > 1:
            raise ValueError("ambiguous local product")
        if any(a.group not in groups for a in self.areas if a.group is not None):
            raise ValueError("missing group")
        return self


class ReleaseDetails(Model):
    status: Literal["finished", "settled"] = "settled"
    release: str = Field(
        default="", max_length=32, pattern=r"^(?:[vV]?\d+(?:\.\d+){0,4}(?:[-+][A-Za-z0-9.]{1,14})?)?$"
    )
    released: StrictBool = False
    note: str = Field(default="", max_length=220, pattern=r"^[^\x00-\x1f]+$|^$")


class Milestone(ReleaseDetails):
    area: Key
    group: Key | None = None
    name: Name
    confirmed_at: Revision
    resumed_at: Revision | None = None

    def belongs_to(self, area, group):
        # For a project decision, area is only where it was recorded.
        return self.group == group if self.group is not None else self.area == area

    def holds(self, item):
        return self.resumed_at is None and self.belongs_to(item.id, item.group)


class Portfolio(Model):
    revision: Revision
    snapshot: PortfolioSnapshot | None = None
    selected: list[Area] = Field(default_factory=list)
    unavailable: list[Key] = Field(default_factory=list)
    issue: Issue | None = None
    suggested: list[Key] = Field(default_factory=list)
    milestones: list[Milestone] = Field(default_factory=list)


class PortfolioUpdate(Consent):
    revision: Revision


class PortfolioChoice(PortfolioUpdate):
    action: Literal["include", "remove"]
    areas: list[Key] = Field(min_length=1, max_length=24)

    @model_validator(mode="after")
    def distinct(self):
        if len(set(self.areas)) != len(self.areas):
            raise ValueError("duplicate selections")
        return self


class PortfolioQuestion(Model):
    revision: Revision
    area: Key | None = None
    question: str = Field(min_length=1, max_length=300, pattern=r"^[^\x00-\x1f]+$")


class MarkFinished(PortfolioUpdate, ReleaseDetails):
    area: Key
    project_wide: StrictBool = False


class Resume(PortfolioUpdate):
    area: Key
    confirmed_at: Revision
