"""Shared local reading state. No audio, arbitrary CSS, provider or file inputs."""

from typing import Annotated, Literal, Self

from pydantic import Field, StrictBool, StrictFloat, StrictInt, StringConstraints, model_validator

from app.schemas.companion import DialogueCard, DialogueView, Draft, Scope
from app.schemas.contracts import Model
from app.schemas.library import Decision, Identifier, SourceEvidence, Version


class ReadingPreferences(Model):
    font: Literal["system", "serif", "sans", "mono", "kai", "song_medium", "sans_medium"] = "system"
    font_size: Annotated[StrictInt, Field(ge=12, le=36)] = 18
    line_height: Annotated[StrictFloat, Field(ge=1.2, le=2.6, allow_inf_nan=False)] = 1.8
    paper: Literal["white", "ivory", "sage", "gray", "custom", "mist", "night"] = "ivory"
    custom_color: Annotated[str, StringConstraints(pattern=r"^#[0-9a-fA-F]{6}$")] = "#FAF8F2"
    theme: Literal["light", "dark"] = "light"


class ReadingPreviewRequest(Model):
    preferences: ReadingPreferences


class SaveSettings(Decision, ReadingPreviewRequest):
    pass


class ReadingPreview(Model):
    text: str
    background: str
    foreground: str


class Settings(ReadingPreviewRequest):
    schema_version: Literal["reading.space.v1"] = "reading.space.v1"
    version: Version
    defaults: ReadingPreferences
    preview: ReadingPreview


class Session(DialogueCard):
    title: str
    available: bool


class ReadingHistory(Model):
    schema_version: Literal["reading.space.v1"] = "reading.space.v1"
    version: Version
    current_id: Identifier | None
    items: list[Session]
    more: bool


class ReadingSwitch(Decision):
    dialogue_id: Identifier
    dialogue_version: Version


class Question(Decision):
    request_id: Identifier
    question: Draft
    scope: Scope
    mode: Literal["text", "transcript"]
    transcript_confirmed: StrictBool = False
    pin_id: Identifier | None = None
    pin_version: Version | None = None
    dialogue_id: Identifier | None = None
    dialogue_version: Version | None = None

    @model_validator(mode="after")
    def valid(self) -> Self:
        if not self.question.strip() or self.transcript_confirmed != (self.mode == "transcript"):
            raise ValueError("check the transcription before submitting")
        if (self.pin_id is None) != (self.pin_version is None) or (self.dialogue_id is None) != (
            self.dialogue_version is None
        ):
            raise ValueError("a target needs a revision")
        if (self.pin_id is None) == (self.dialogue_id is None):
            raise ValueError("choose a single target")
        return self


class Current(Model):
    schema_version: Literal["reading.space.v1"] = "reading.space.v1"
    version: Version
    dialogue: DialogueView | None
    title: str
    sources: list[SourceEvidence]


class Permission(Model):
    key: str
    label: str
    scope: str


class Permissions(Model):
    schema_version: Literal["reading.space.v1"] = "reading.space.v1"
    allowed: list[Permission]
    blocked: list[Permission]


class ReadingSessionTopic(Model):
    id: Identifier
    version: Version
    available: bool
    current: bool
    title: str
    first_question: str
    latest_question: str
    has_draft: bool


class ReadingSessionTopics(Model):
    schema_version: Literal["reading.session.topics.v1"] = "reading.session.topics.v1"
    version: Version
    items: list[ReadingSessionTopic]
    more: bool
