"""Only server-held, current records may provide topic and evidence content."""

from datetime import date
from typing import Annotated, Literal, Self

from pydantic import Field, StrictInt, StringConstraints, model_validator

from app.schemas.contracts import Model
from app.schemas.insights import Kind
from app.schemas.library import Identifier, Label, ProgressField, Version

Subject = Literal["retrieval", "vision", "privacy", "agent", "capacity", "ingest", "model", "discovery"]
RawText = Annotated[str, StringConstraints(strip_whitespace=False, min_length=1, max_length=320)]


class TopicQuery(Model):
    project_id: Identifier | None = None
    project_version: Version | None = None
    offset: StrictInt = Field(default=0, ge=0, le=1_000_000)
    limit: StrictInt = Field(default=3, ge=1, le=5)

    @model_validator(mode="after")
    def explicit(self) -> Self:
        if self.project_id is None and self.project_version is not None:
            raise ValueError("project required")
        if self.project_id is not None and self.offset:
            raise ValueError("no offset for a selected project")
        return self


class Position(Model):
    id: Identifier
    version: Version
    edition_id: Identifier
    start: StrictInt = Field(ge=0)
    end: StrictInt = Field(gt=0)

    @model_validator(mode="after")
    def bounds(self) -> Self:
        if not 0 < self.end - self.start <= 320:
            raise ValueError("invalid span")
        return self


class ReferenceQuery(Position):
    project_id: Identifier
    project_version: Version
    key: Subject


class Reference(Position):
    title: str
    kind: Literal["original", "manual"]
    quote: RawText

    @model_validator(mode="after")
    def exact_size(self) -> Self:
        if self.end - self.start != len(self.quote) or not self.quote.strip():
            raise ValueError("unbound span")
        return self


class Topic(Model):
    key: Subject
    technology: str
    question: str
    depth: Literal["了解适用条件", "对比选型", "样例验证", "验收与回退验证"]
    reason: str
    fields: list[ProgressField]
    gap: str
    missing: list[str]
    materials: list[Reference]
    more_possible: bool


class Plan(Model):
    id: Identifier
    version: Version
    name: Label
    stage: str
    next_step: str
    risk: str
    due: date | None
    urgency: Literal["undated", "overdue", "today", "upcoming", "later"]
    review_fields: list[ProgressField]
    pending: list[ProgressField]
    conflicts: list[ProgressField]
    topics: list[Topic]


class Highlight(Model):
    id: Identifier
    version: Version
    title: str
    kind: Kind
    label: str


class TopicPage(Model):
    schema_version: Literal["topics.v1"] = "topics.v1"
    today: date
    horizon_days: int
    total: int
    offset: int
    projects: list[Plan]
    breakthroughs: list[Highlight]
    news_path: Literal["/api/v1/news"] = "/api/v1/news"
