"""Desktop read-only continuous feed. A position is not an access capability."""

from datetime import date
from typing import Annotated, Literal, Self

from pydantic import Field, StrictBool, StrictInt, StringConstraints, model_validator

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
    favorites_only: StrictBool = False
    daily_only: StrictBool = False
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


class DailyReport(Model):
    id: Identifier
    version: Version
    title: str
    position: Annotated[StrictInt, Field(ge=1)]
    sectioned: bool = Field(default=False, exclude_if=lambda value: not value)


class DailyOriginal(Model):
    """Text retained in the delivery, never a fetched copy of an external article."""

    state: Literal["available", "missing", "ambiguous"]
    text: Annotated[str, StringConstraints(strip_whitespace=False)] = ""
    url: str = ""
    report: DailyReport | None = None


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
    daily_original: DailyOriginal | None = None


class Window(Model):
    schema_version: Literal["reading.feed.v1"] = "reading.feed.v1"
    snapshot: Token
    today: date


class ProjectSignal(Model):
    """Local evidence of relevance, separate from both the article and the AI note."""

    project_id: Identifier
    name: str
    basis: Literal["linked", "name", "stage", "next_step"]
    term: str
    saved_version: int = Field(ge=0)


class FeedPage(Window):
    items: list[FeedItem]
    next_cursor: Token | None = None
    project_signals: dict[Key, ProjectSignal] = Field(default_factory=dict)


class FeedDetail(Window):
    item: FeedItem
    body: Annotated[str, StringConstraints(strip_whitespace=False)]
    body_kind: Literal["original", "manual", "missing", "unknown", "excerpt", "review"]
    original_title: str
    url: str
    entry_evidence: EntryEvidence | None = None
    article_evidence: Evidence | None = None
    # Desktop only. Never add an entry identifier to a phone projection.
    daily_edition_id: Identifier | None = None
    previous: FeedLink | None
    next: FeedLink | None
    return_key: Key


class Count(Model):
    day: date
    count: int


class Calendar(Window):
    days: list[Count]
    next_before: date | None = None
