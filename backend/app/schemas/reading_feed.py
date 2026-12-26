"""Desktop read-only continuous feed. A position is not an access capability."""

from datetime import date
from typing import Annotated, Literal, Self

from pydantic import Field, StrictInt, StringConstraints, model_validator

from app.schemas.contracts import Model
from app.schemas.insights import Evidence
from app.schemas.library import EntryEvidence, Identifier, Version
from app.schemas.reading_time import ReadingTime

Section = Literal["all", "news", "tech", "product", "research"]
Key = Annotated[str, StringConstraints(pattern=r"^(article|entry):[a-f0-9]{32}$")]
Token = Annotated[str, StringConstraints(min_length=1, max_length=200, pattern=r"^[A-Za-z0-9_.:-]+$")]
Limit = Annotated[StrictInt, Field(ge=1, le=50)]


class Scope(Model):
    section: Section = "all"
    q: Annotated[str, StringConstraints(max_length=140, pattern=r"^[^\x00-\x1f]*$")] = ""
    day: date | None = None
    project_id: Identifier | None = None
    snapshot: Token | None = None


class Listing(Scope):
    cursor: Token | None = None
    anchor: Key | None = None
    limit: Limit = 20

    @model_validator(mode="after")
    def one_position(self) -> Self:
        if self.cursor and self.anchor:
            raise ValueError("choose one position")
        return self


class Open(Scope):
    key: Key
    version: Version | None = None
    anchor: Key | None = None


class Days(Scope):
    before: date | None = None
    limit: Limit = 31


class FeedLink(Model):
    key: Key
    title: str
    version: Version


class FeedItem(FeedLink):
    id: Identifier
    section: Section
    summary: str
    summary_kind: Literal["ai", "excerpt", "missing"]
    model: str = ""
    published_at: int
    stated_date: bool = False
    stated_time: bool = False
    time_info: ReadingTime = Field(default_factory=ReadingTime)
    day: date
    day_end: bool
    today_end: bool
    source: str
    risk: str
    missing: str
    topic: str = ""
    tags: list[str] = Field(default_factory=list)
    project_ids: list[Identifier]
    favorite: bool
    corrected: bool


class Window(Model):
    schema_version: Literal["reading.feed.v1"] = "reading.feed.v1"
    snapshot: Token
    today: date


class FeedPage(Window):
    items: list[FeedItem]
    next_cursor: Token | None = None


class FeedDetail(Window):
    item: FeedItem
    body: Annotated[str, StringConstraints(strip_whitespace=False)]
    body_kind: Literal["original", "manual", "missing", "unknown", "excerpt", "review"]
    original_title: str
    url: str
    entry_evidence: EntryEvidence | None = None
    article_evidence: Evidence | None = None
    previous: FeedLink | None
    next: FeedLink | None
    return_key: Key


class Count(Model):
    day: date
    count: int


class Calendar(Window):
    days: list[Count]
    next_before: date | None = None
