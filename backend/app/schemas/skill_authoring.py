"""No request may supply a provider, a model name, connection details or a tool."""

from typing import Literal

from pydantic import StrictBool, field_validator

from app.schemas.contracts import Model, Provider
from app.schemas.library import Consent, Identifier, Version
from app.schemas.skill_drafts import Brief, Key, Proposal


class AuthorIntent(Model):
    skill: Key
    skill_version: Version
    brief: Brief


class AuthorPreview(AuthorIntent):
    schema_version: Literal["skill.author.v1"] = "skill.author.v1"
    id: Identifier
    title: str
    provider: Provider
    target: str
    model: str
    preference_version: Version
    metered: bool
    expires_at: int


class AuthorRequest(AuthorIntent):
    id: Identifier


class AuthorConfirm(AuthorRequest, Consent):
    public_only: Literal[True]
    accept_metered: StrictBool

    @field_validator("public_only", mode="before")
    @classmethod
    def attest_public(cls, value):
        if value is not True:
            raise ValueError("explicit confirmation required")
        return True


class AuthorCancel(Consent):
    id: Identifier


class AuthorResult(Model):
    schema_version: Literal["skill.author.v1"] = "skill.author.v1"
    id: Identifier
    status: Literal["pending", "done", "failed", "cancelled"]
    proposal: Proposal | None = None
