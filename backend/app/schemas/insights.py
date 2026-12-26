"""Wire contracts for the authenticated desk. PressItem is the only portable article view."""

from typing import Annotated, Literal, Self

from pydantic import Field, StrictBool, StrictInt, StringConstraints, model_validator

from app.schemas.contracts import Model
from app.schemas.library import Consent, Decision, Identifier, Tag, Version

Kind = Literal["announcement", "benchmark", "feedback", "practice", "lead"]
Channel = Literal["official", "independent", "community", "practice", "unknown"]
Revision = Annotated[StrictInt, Field(ge=0)]
Line = Annotated[str, StringConstraints(min_length=1, max_length=300, pattern=r"^[^\x00-\x1f]+$")]
Short = Annotated[str, StringConstraints(max_length=240, pattern=r"^[^\x00-\x1f]*$")]
Topic = Annotated[
    str,
    StringConstraints(min_length=3, max_length=84, pattern=r"^[A-Za-z0-9一-龥][A-Za-z0-9一-龥 ._+-]*$"),
]
Days = Annotated[StrictInt, Field(ge=0, le=30)]


class Choice(Consent):
    version: Revision


class Facts(Model):
    scope: Short = ""
    task: Short = ""
    conditions: Short = ""
    comparison: Short = ""
    result: Short = ""
    limitation: Short = ""


class Review(Decision):
    topic: Topic
    kind: Literal["announcement", "benchmark", "feedback"]
    facts: Facts

    @model_validator(mode="after")
    def explicit_version(self) -> Self:
        import re

        if not re.search(r"\d", self.topic) or not re.search(r"[A-Za-z一-龥]", self.topic):
            raise ValueError("model and version required")
        if not self.facts.result or (self.kind == "benchmark" and not self.facts.task):
            raise ValueError("evidence required")
        return self


class Evidence(Model):
    id: Identifier
    version: Version
    source: str
    channel: Channel
    kind: Kind
    topic: str
    title: str
    url: str
    excerpt: str
    facts: Facts
    reviewed: bool
    archived: bool = False
    published_at: int
    received_at: int
    stated_date: bool
    stated_time: bool = False
    origin_ids: list[Identifier]
    saved_version: Revision = 0
    project_id: Identifier | None = None


class TopicView(Model):
    topic: str
    label: str
    evidence: list[Evidence]
    gaps: list[str]
    suggestion: str
    references: list[Identifier]
    total: int


class NewsPage(Model):
    groups: list[TopicView]
    total: int
    offset: int
    personalized: bool


class Recipe(Model):
    title: Line
    applies: Line
    limit: Line
    steps: list[Line] = Field(min_length=2, max_length=8)
    example: Line
    template: str = Field(min_length=8, max_length=1200)


class Save(Choice):
    project_id: Identifier | None
    recipe: Recipe | None = None
    article_version: Version | None = None


class Method(Recipe):
    key: str
    source: str
    url: str
    terms: list[str]
    saved_version: Revision = 0
    project_id: Identifier | None = None
    article_version: Version | None = None


class MethodPage(Model):
    items: list[Method]
    note: str


class SavedView(Model):
    target: str
    version: Version
    title: str
    excerpt: str
    source: str
    url: str
    kind: Literal["method", "article", "recipe"]
    project_id: Identifier | None
    project_name: str | None
    method: Method | None
    evidence: Evidence | None
    updated_at: int


class SavedPage(Model):
    items: list[SavedView]
    total: int
    offset: int


class Options(Model):
    prefer: list[Tag] = Field(default_factory=list, max_length=6)
    reduce: list[Tag] = Field(default_factory=list, max_length=6)
    days: Days | None = None


class SavePreferences(Choice, Options):
    @model_validator(mode="after")
    def distinct(self) -> Self:
        from unicodedata import normalize

        keys = [normalize("NFKC", value).casefold() for value in self.prefer + self.reduce]
        if len(set(keys)) != len(keys) or (not keys and self.days is None):
            raise ValueError("provide distinct, explicit choices")
        return self


class Pause(Decision):
    paused: StrictBool


class Preferences(Options):
    version: Revision = 0
    state: Literal["empty", "active", "paused"] = "empty"
    confirmed_at: int | None = None
    basis: str = ""
    default_days: int


class PressItem(Model):
    state: Literal["available", "withdrawn", "corrected"]
    title: str = ""
    topic: str = ""
    kind: Kind | None = None
    excerpt: str = ""
    url: str = ""
    source: str = ""
    published_at: int | None = None
    received_at: int | None = None
    late: bool = False
    stated_date: bool = False
    stated_time: bool = False
    method: str = ""
    step: str = ""
