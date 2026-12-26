"""Topic discovery is read-only. A candidate never grants a link or a citation."""

from typing import Literal

from pydantic import Field, StrictBool, StrictInt

from app.schemas.contracts import Model
from app.schemas.library import Identifier, Version
from app.schemas.project_topics import Position, RawText


class Cursor(Model):
    score: StrictInt = Field(ge=1, le=1000)
    linked: StrictBool
    updated_at: StrictInt = Field(ge=0, le=2**63 - 1)
    id: Identifier


class Query(Model):
    project_id: Identifier
    project_version: Version
    limit: StrictInt = Field(default=8, ge=1, le=20)
    cursor: Cursor | None = None


class Candidate(Position):
    title: str
    quote: RawText
    linked: bool
    state: Literal["unlinked", "ready", "local_only"]


class Page(Model):
    schema_version: Literal["topics.recall.v1"] = "topics.recall.v1"
    project_id: Identifier
    project_version: Version
    scanned: int
    items: list[Candidate]
    next_cursor: Cursor | None
    more_possible: bool
