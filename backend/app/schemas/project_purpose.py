"""A single public purpose draft. The client cannot supply context, a name or a model."""

from typing import Annotated, Literal

from pydantic import StrictBool, StringConstraints, field_validator

from app.schemas.contracts import Model, Provider
from app.schemas.library import Consent, Identifier, Version

# Do not let the global strip setting silently accept a newline at either end.
_LINE = r"^[^\x00-\x1f\x7f-\x9f\u2028\u2029]+$"
Brief = Annotated[
    str, StringConstraints(strip_whitespace=False, min_length=1, max_length=300, pattern=_LINE)
]
Intro = Annotated[
    str, StringConstraints(strip_whitespace=False, min_length=1, max_length=500, pattern=_LINE)
]


class ProjectPurposeIntent(Model):
    project_id: Identifier
    project_version: Version
    brief: Brief

    @field_validator("brief")
    @classmethod
    def exact_brief(cls, value):
        if value != value.strip():
            raise ValueError("use one non-empty line")
        return value


class ProjectPurposePreview(Model):
    id: Identifier
    name: str
    brief: Brief
    provider: Provider
    target: str
    model: str
    metered: bool
    expires_at: int


class ProjectPurposeRequest(ProjectPurposeIntent):
    id: Identifier


class ProjectPurposeConfirm(ProjectPurposeRequest, Consent):
    public_only: Literal[True]
    accept_metered: StrictBool

    @field_validator("public_only", mode="before")
    @classmethod
    def public_consent(cls, value):
        if value is not True:
            raise ValueError("explicit public consent required")
        return True


class ProjectPurposeCancel(Consent):
    id: Identifier


class ProjectPurposeDraft(Model):
    intro: Intro


class ProjectPurposeResult(Model):
    id: Identifier
    status: Literal["pending", "done", "failed", "cancelled"]
    intro: Intro | None = None
