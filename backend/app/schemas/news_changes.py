"""Local administrator decisions, separate from untrusted report text."""

from typing import Annotated, Literal, Self

from pydantic import Field, StrictBool, StrictInt, StringConstraints, model_validator

from app.schemas.contracts import Model
from app.schemas.insights import Facts, Topic
from app.schemas.library import Consent, Identifier, Version

Key = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")]
Number = Annotated[StrictInt, Field(ge=1, le=2147483647)]
Role = Literal["announcement", "vendor_test", "independent_test", "feedback", "repost", "rumor"]
Action = Literal["publish", "correct", "withdraw", "reopen"]
Stance = Literal["support", "refute", "neutral"]


class Identity(Model):
    event: Key
    topic: Topic
    record: Key
    publisher: Key
    study: Key
    role: Role


class NewsDecision(Consent, Identity):
    revision: Number
    action: Action
    article_id: Identifier | None = None
    article_version: Number | None = None
    stance: Stance = "neutral"

    @model_validator(mode="after")
    def reference_required(self) -> Self:
        if self.action == "withdraw":
            if self.article_id or self.article_version or self.stance != "neutral":
                raise ValueError("withdrawal cannot supply a new claim")
        elif not self.article_id or not self.article_version:
            raise ValueError("missing article version")
        if self.role != "independent_test" and self.stance != "neutral":
            raise ValueError("only independent tests have a stance")
        return self


class Recorded(Model):
    result: Literal["accepted", "duplicate", "late"]
    record: Key
    revision: Number


class NewsTimelineQuery(Model):
    event: Key
    topic: Topic
    history: StrictBool = False
    offset: Annotated[StrictInt, Field(ge=0, le=10_000_000)] = 0
    limit: Annotated[StrictInt, Field(ge=1, le=50)] = 20


class Entry(Model):
    record: Key
    publisher: Key
    study: Key
    role: Role
    revision: Number
    action: Action
    status: Literal["current", "withdrawn", "superseded", "unavailable"]
    stance: Stance
    counted: bool = False
    verified: bool = False
    article_id: Identifier | None = None
    article_version: Version | None = None
    receipt: Identifier | None = None
    title: str = ""
    quote: str = ""
    url: str = ""
    facts: Facts | None = None


class Timeline(Model):
    schema_version: Literal["news.timeline.v1"] = "news.timeline.v1"
    event: Key
    topic: Topic
    history: bool
    total: int
    offset: int
    more: bool
    items: list[Entry]
    independent_on_page: int
    assessment: Literal["partial", "unconfirmed", "supported", "refuted", "conflicting"]
    gaps: list[str]


class Lookup(Model):
    """Recover locally confirmed identifiers without retaining a client-side list."""

    article_id: Identifier | None = None
    offset: Annotated[StrictInt, Field(ge=0, le=10_000_000)] = 0
    limit: Annotated[StrictInt, Field(ge=1, le=50)] = 20


class Binding(Identity):
    revision: Number
    action: Action


class Directory(Model):
    schema_version: Literal["news.records.v1"] = "news.records.v1"
    items: list[Binding]
    offset: int
    more: bool
