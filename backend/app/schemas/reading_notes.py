"""Only the reader's own thought is editable. Never accept a cached quote or a new target."""

from typing import Annotated, Literal

from pydantic import StringConstraints

from app.schemas.library import Consent, Decision, Identifier, Version
from app.schemas.reading import PinView, ReadingCard

MAX_THOUGHT = 1024
Thought = Annotated[str, StringConstraints(strip_whitespace=False, max_length=MAX_THOUGHT)]


class ReadingNoteCreate(Consent):
    pin_id: Identifier
    pin_version: Version
    thought: Thought = ""


class ReadingNoteEdit(Decision):
    thought: Thought


class ReadingNoteCard(ReadingCard):
    updated_at: int


class ReadingNoteDetail(ReadingNoteCard):
    thought: Thought
    status: Literal["available", "removed", "unavailable"]
    message: str
    pin: PinView | None
