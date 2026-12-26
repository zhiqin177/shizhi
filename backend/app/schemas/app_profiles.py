"""Local application classification, scoped read consent and collection are separate decisions."""

from typing import Annotated, Literal, Self

from pydantic import Field, StrictBool, StringConstraints, field_validator, model_validator

from app.schemas.collection import Plan
from app.schemas.contracts import Model
from app.schemas.library import Consent, Decision, Identifier, Version

Purpose = Literal["research", "progress", "reports"]
PreviewID = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]


class Classification(Model):
    name: str = Field(min_length=1, max_length=32)
    purpose: Purpose
    app: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_]{0,47}$")
    discovery_version: Version | None = None
    profile_id: Identifier | None = None
    version: Version | None = None

    @field_validator("name", mode="before")
    @classmethod
    def single_line(cls, value):
        # Check before trimming: a pasted trailing newline must not disappear.
        if isinstance(value, str) and not value.isprintable():
            raise ValueError("use one line for the application name")
        return value

    @model_validator(mode="after")
    def target(self) -> Self:
        if (self.profile_id is None) != (self.version is None):
            raise ValueError("editing requires a profile and revision")
        if self.profile_id and (self.app or self.discovery_version):
            raise ValueError("editing cannot replace provenance")
        if (self.app is None) != (self.discovery_version is None):
            raise ValueError("a discovery choice requires a snapshot")
        return self


class ClassificationPreview(Model):
    schema_version: Literal["app.classification.v1"] = "app.classification.v1"
    preview_id: PreviewID
    name: str
    purpose: Purpose
    basis: str
    scope: str
    impact: str
    schedule: Plan


class ConfirmClassification(Classification, Consent):
    preview_id: PreviewID


class AppProfileCard(Model):
    schema_version: Literal["app.profile.v1"] = "app.profile.v1"
    id: Identifier
    version: Version
    name: str
    purpose: Purpose
    app: str | None
    scope: str
    schedule: Plan
    readable: bool
    collecting: bool
    source_id: Identifier | None
    source_version: Version | None
    project_id: Identifier | None


class ReadPermission(Decision):
    enabled: StrictBool
    location: str | None = Field(default=None, min_length=1, max_length=1024)
    project_id: Identifier | None = None
    project_version: Version | None = None

    @model_validator(mode="after")
    def target(self) -> Self:
        if self.enabled != bool(self.location) or (self.project_id is None) != (
            self.project_version is None
        ):
            raise ValueError("select one exact location and a version for a project")
        if not self.enabled and self.project_id:
            raise ValueError("revocation needs no scope")
        return self


class ProfilePlan(Decision):
    schedule: Plan


class CollectionSwitch(Decision):
    enabled: StrictBool
