"""Loopback-only settings. The phone never supplies a capability or a summary."""

from typing import Literal

from pydantic import Field, StrictBool, StrictInt, model_validator

from app.schemas.contracts import Model
from app.schemas.library import Decision, Identifier, Version
from app.schemas.phone_progress import PhoneProgressVersions, Token


class PhoneOptions(Model):
    public_news: StrictBool
    research: StrictBool
    projects: StrictBool


class PhoneScopeChange(PhoneOptions, Decision):
    pass


class SingleSetting(Decision):
    setting: Literal["public_news", "research", "projects", "upgrade"]
    enabled: StrictBool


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


class ReviewedSummary(ApproveSummary):
    preview_id: Token


class SharedCard(SharedSummary):
    id: Identifier


class PhonePermissions(PhoneOptions):
    schema_version: Literal["phone.scope.v1"] = "phone.scope.v1"
    version: Version
    legacy: bool
    summaries: list[SharedCard]


# Desktop selectors contain no bodies, paths, phone keys or project fields.
class CandidateQuery(Model):
    version: Version
    kind: Literal["research", "projects", "public_news"]
    query: str = Field(default="", max_length=140, pattern=r"^[^\x00-\x1f\x7f]*$")
    offset: StrictInt = Field(default=0, ge=0, le=10_000_000)


class Candidate(Model):
    id: Identifier
    version: Version
    title: str = Field(min_length=1, max_length=300)
    intro_version: StrictInt = Field(ge=0)
    updated_at: StrictInt = Field(ge=0)


class Candidates(Model):
    schema_version: Literal["phone.candidates.v1"] = "phone.candidates.v1"
    version: Version
    kind: Literal["research", "projects", "public_news"]
    offset: StrictInt
    more: bool
    items: list[Candidate] = Field(max_length=12)


class ProjectSelection(Model):
    version: Version
    source_id: Identifier
    source_version: Version
    intro_version: StrictInt = Field(ge=0)


class ProgressSelection(ProjectSelection):
    schema_version: Literal["phone.progress.selection.v1"] = "phone.progress.selection.v1"
    scope_versions: PhoneProgressVersions


class CopyApproval(Model):
    article_id: Identifier
    # If the original changed or disappeared, only the removal handle is usable.
    title: str | None = None
    article_version: Version | None = None


class CopyApprovals(Model):
    schema_version: Literal["phone.copies.v1"] = "phone.copies.v1"
    version: Version
    items: list[CopyApproval] = Field(max_length=20)


class CopyPreview(Model):
    schema_version: Literal["phone.copy.preview.v1"] = "phone.copy.preview.v1"
    version: Version
    article_id: Identifier
    article_version: Version
    title: str = Field(min_length=1, max_length=300)
    text: str = Field(min_length=1, max_length=8192)
    preview_id: Token
    approved: bool
    replaces: bool


class CopyResult(Model):
    schema_version: Literal["phone.copy.result.v1"] = "phone.copy.result.v1"
    version: Version
    article_id: Identifier
    approved: bool
