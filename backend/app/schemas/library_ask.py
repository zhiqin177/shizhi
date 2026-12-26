"""Versioned, read-only cross-document questions. Every item can be resolved verbatim."""

from typing import Annotated, Literal

from pydantic import Field, StrictBool, StringConstraints

from app.schemas.contracts import Model
from app.schemas.library import Identifier
from app.schemas.project_topics import Position, RawText

Question = Annotated[str, StringConstraints(min_length=1, max_length=140, pattern=r"^[^\x00-\x1f]+$")]


class Ask(Model):
    q: Question
    project_id: Identifier | None = None


class Citation(Position):
    project_id: Identifier | None
    title: str
    quote: RawText


class Reference(Citation):
    body: Annotated[str, StringConstraints(strip_whitespace=False)]


class Answer(Model):
    schema_version: Literal["library.ask.v1"] = "library.ask.v1"
    status: Literal["evidence", "partial", "conflict", "empty", "clarify"]
    message: str
    queries: list[Question] = Field(min_length=1, max_length=5)
    items: list[Citation] = Field(max_length=6)
    truncated: StrictBool = False
