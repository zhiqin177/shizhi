"""Whitelisted progress for a single reader. No automatic metadata or source fields."""

import re
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import Field, StrictInt, field_validator

from app.schemas.contracts import Model
from app.schemas.library import Decision, Identifier, Version

Token = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Day = Annotated[str, Field(min_length=1, max_length=14)]
Line = Annotated[str, Field(min_length=1, max_length=64)]


class PhoneProgressCard(Model):
    alias: str = Field(min_length=1, max_length=32)
    glyph: Literal["layers", "voice", "folder"] | None = None
    stage: str = Field(max_length=24)
    updated: str = Field(pattern=r"^(?:[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2})?$")
    latest: str = Field(min_length=1, max_length=140)
    next: str = Field(max_length=120)
    due: str = Field(pattern=r"^(?:[0-9]{4}-[0-9]{2}-[0-9]{2})?$")
    history: list[tuple[Day, Line]] = Field(max_length=5)

    @field_validator("updated")
    @classmethod
    def local_minute(cls, value):
        if value:
            datetime.fromisoformat(value)
        return value

    @field_validator("due")
    @classmethod
    def valid_date(cls, value):
        if value:
            date.fromisoformat(value)
        return value

    @field_validator("history")
    @classmethod
    def calendar(cls, values):
        for day, _ in values:
            if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", day):
                date.fromisoformat(day)
            elif m := re.fullmatch(r"([0-9]{1,2}) ?月 ?([0-9]{1,2}) ?日", day):
                date(2000, int(m[1]), int(m[2]))
            else:
                raise ValueError("invalid progress date")
        return values


class PhoneProgressVersions(Model):
    progress: Token
    due: Token


class PhoneProgressDraft(Model):
    version: Version
    source_id: Identifier
    source_version: Version
    intro_version: StrictInt = Field(ge=0)
    scope_versions: PhoneProgressVersions
    progress: PhoneProgressCard


class PhoneProgressConfirm(PhoneProgressDraft, Decision):
    preview_id: Token


class PhoneProgressPreview(Model):
    schema_version: Literal["phone.progress.preview.v1"] = "phone.progress.preview.v1"
    progress: PhoneProgressCard
    replaces: bool
    preview_id: Token


class PhoneProgressApproval(Model):
    id: Identifier
    source_id: Identifier
    source_version: Version
    intro_version: StrictInt = Field(ge=0)
    progress: PhoneProgressCard


class PhoneProgressApprovals(Model):
    schema_version: Literal["phone.progress.v1"] = "phone.progress.v1"
    version: Version
    items: list[PhoneProgressApproval] = Field(max_length=20)


class PhoneProjectsPage(Model):
    schema_version: Literal["phone.projects.v1"] = "phone.projects.v1"
    items: list[PhoneProgressCard] = Field(max_length=20)
