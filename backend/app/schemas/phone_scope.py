"""Loopback-only settings. The phone never supplies a capability or a summary."""

from typing import Literal

from pydantic import Field, StrictBool, StrictInt, model_validator

from app.schemas.contracts import Model
from app.schemas.library import Decision, Identifier, Version


class PhoneOptions(Model):
    public_news: StrictBool
    research: StrictBool
    projects: StrictBool


class PhoneScopeChange(PhoneOptions, Decision):
    pass


class SharedSummary(Model):
    kind: Literal["research", "projects"]
    source_id: Identifier
    source_version: Version
    summary: str = Field(min_length=1, max_length=140)


class SummaryDraft(SharedSummary):
    version: Version
    intro_version: StrictInt = Field(default=0, ge=0)

    @model_validator(mode="after")
    def intro_only_for_projects(self):
        if self.kind != "projects" and self.intro_version:
            raise ValueError("only projects have an introduction")
        return self


class SummaryPreview(Model):
    schema_version: Literal["phone.summary.preview.v1"] = "phone.summary.preview.v1"
    title: Literal["研究摘要", "项目摘要"]
    summary: str = Field(min_length=1, max_length=140)
    replaces: bool
    preview_id: str = Field(pattern=r"^[a-f0-9]{64}$")


class ApproveSummary(SummaryDraft, Decision):
    # Original clients already display a draft locally and send explicit consent.
    preview_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class SharedCard(SharedSummary):
    id: Identifier


class PhonePermissions(PhoneOptions):
    schema_version: Literal["phone.scope.v1"] = "phone.scope.v1"
    version: Version
    legacy: bool
    summaries: list[SharedCard]
