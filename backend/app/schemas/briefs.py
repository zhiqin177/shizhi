"""Explicit, shared projection for the two reading surfaces. No local locators or credentials."""

from typing import Annotated, Literal

from pydantic import Field, SecretStr, StrictInt, StringConstraints, field_validator

from app.schemas.contracts import Model
from app.schemas.insights import PressItem
from app.schemas.library import Consent, EntryKind, Identifier, OriginKind
from app.schemas.reading_time import ReadingTime

DeviceLabel = Annotated[
    str, StringConstraints(min_length=1, max_length=30, pattern=r"^[^\x00-\x1f/\\\x7f]+$")
]


class IssueTime(Model):
    kind: Literal["noon", "evening"]
    start_at: int
    cutoff: int
    created_at: int
    catch_up: bool


class Action(Model):
    name: str
    stage: str
    next_step: str
    due: str | None
    risk: str
    confirmed_at: int
    changed: bool
    near: bool = False


class ReadingItem(Model):
    state: Literal["available", "corrected", "withdrawn"]
    category: EntryKind | None = None
    title: str = ""
    excerpt: str = ""
    missing: bool = False
    sources: list[OriginKind] = Field(default_factory=list)
    published_at: int | None = None
    received_at: int | None = None
    late: bool = False
    revision: Literal["import", "manual", "answer", "update"] | None = None


class Reading(Model):
    as_of: int
    start_at: int
    next_at: int
    generating: bool
    last_success: int | None
    latest: IssueTime | None
    history: list[IssueTime]
    more_history: bool
    issue: IssueTime | None
    synced_at: int | None
    incomplete: int
    pending: int
    actions: list[Action]
    items: list[ReadingItem]
    news: list[PressItem] = Field(default_factory=list)
    news_total: int = 0
    news_offset: int = 0
    total: int
    offset: int


class GrantRequest(Consent):
    label: DeviceLabel


class Approval(Consent):
    grant_id: Identifier
    digits: SecretStr

    @field_validator("digits")
    @classmethod
    def check_digits(cls, value):
        digits = value.get_secret_value()
        if not (digits.isascii() and digits.isdigit() and len(digits) == 6):
            raise ValueError("invalid digits")
        return value


class CancelGrant(Consent):
    grant_id: Identifier


class PairInput(Model):
    id: Identifier
    public_key: str = Field(pattern=r"^B[A-Za-z0-9_-]{86}$")


class Envelope(Model):
    id: Identifier
    iv: str = Field(pattern=r"^[A-Za-z0-9_-]{16}$")
    encrypted: str = Field(min_length=22, pattern=r"^[A-Za-z0-9_-]+$")


class ReaderRequest(Envelope):
    encrypted: str = Field(min_length=22, max_length=800, pattern=r"^[A-Za-z0-9_-]+$")


class Query(Model):
    cutoff: Annotated[StrictInt, Field(ge=1, le=253402300799999)] | None = None
    before: Annotated[StrictInt, Field(ge=1, le=253402300799999)] | None = None
    offset: Annotated[StrictInt, Field(ge=0, le=10000000)] = 0
    news_offset: Annotated[StrictInt, Field(ge=0, le=10000000)] = 0


class Command(Query):
    operation: Literal["status", "read", "feed", "news", "projects", "logout"]


class PhoneInfo(Model):
    id: Identifier
    label: str
    created_at: int
    expires_at: int
    revoked_at: int | None
    state: Literal["active", "expired", "revoked"]


class GrantInfo(Model):
    id: Identifier
    label: str
    expires_at: int
    requested: bool
    url: str | None


class Phones(Model):
    mode: Literal["disabled", "preview", "relay", "trusted"]
    url: str | None
    grant: GrantInfo | None
    devices: list[PhoneInfo]


class PhoneStory(Model):
    section: Literal["news", "research", "product", "tech"] | None
    day: str | None
    story: ReadingItem | PressItem
    time_info: ReadingTime = Field(default_factory=ReadingTime)


class PhoneWindow(Model):
    schema_version: Literal["phone.feed.v1"] = "phone.feed.v1"
    items: list[PhoneStory]
    next_page: Query | None
    today: str


class PhoneOriginal(Model):
    """No enclosing edition ID, locator, article ID, file name or owner fields."""

    state: Literal["available", "ambiguous", "missing"]
    text: Annotated[str, StringConstraints(strip_whitespace=False, max_length=8192)] = ""
    source: str = ""
    url: str = ""
    position: Annotated[StrictInt, Field(ge=1)] | None = None


class PhonePublicStory(PhoneStory):
    story: PressItem
    original: PhoneOriginal


class PhoneNewsWindow(Model):
    schema_version: Literal["phone.news.v1"] = "phone.news.v1"
    items: list[PhonePublicStory | PhoneStory]
    next_page: Query | None
    today: str
