"""Versioned, local reading contracts. Current page state is never a submission field."""

from typing import Annotated, Literal, Self

from pydantic import StringConstraints, model_validator

from app.schemas.contracts import Model
from app.schemas.library import Consent, Decision, Identifier, SourceEvidence, Version
from app.schemas.reading import PinView, ReadingCard, ReadingSpan

Scope = Literal["selection", "paragraph", "article", "source", "follow_up"]
Outcome = Literal["selected", "excerpt", "source", "clarify", "no_evidence"]
Draft = Annotated[
    str, StringConstraints(max_length=140, strip_whitespace=False, pattern=r"^[^\x00-\x1f]*$")
]


class PinnedAction(Consent):
    pin_id: Identifier
    pin_version: Version


class RememberPlace(PinnedAction):
    previous_id: Identifier | None = None
    previous_version: Version | None = None

    @model_validator(mode="after")
    def paired(self) -> Self:
        if (self.previous_id is None) != (self.previous_version is None):
            raise ValueError("both revision fields required")
        return self


class Place(ReadingCard):
    entry_id: Identifier
    updated_at: int


class Resume(Place):
    pin: PinView


class BeginDialogue(PinnedAction):
    request_id: Identifier
    scope: Scope
    draft: Draft


class ReviseDraft(Decision):
    scope: Scope
    draft: Draft


class SubmitDraft(Decision):
    request_id: Identifier


class DialogueCard(ReadingCard):
    updated_at: int
    turn_count: int
    has_draft: bool


class SentTurn(Model):
    id: Identifier
    number: Version
    dialogue_version: Version


class Answer(Model):
    id: Identifier
    number: Version
    scope: Scope
    question: Draft
    status: Outcome
    message: str
    citation: ReadingSpan | None
    sources: list[SourceEvidence]
    origin_kind: Literal["original", "manual"]
    created_at: int


class DialogueView(DialogueCard):
    schema_version: Literal["companion.v1"] = "companion.v1"
    processing: Literal["local"] = "local"
    draft: Draft
    scope: Scope
    pin: PinView
    turns: list[Answer]
    more: bool


Digest = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class EvidenceRequest(SubmitDraft):
    binding: Digest


class EvidencePreview(Model):
    schema_version: Literal["companion.evidence.v1"] = "companion.evidence.v1"
    version: Version
    binding: Digest
    question: Draft
    selection: int
    sentences: list[str]
    eligible: bool
    provider: Literal["deepseek-flash"] = "deepseek-flash"
    max_calls: Literal[2] = 2


class EvidenceView(Model):
    schema_version: Literal["companion.evidence.v1"] = "companion.evidence.v1"
    request_id: Identifier
    version: Version
    mode: Literal["direct", "related", "clarify", "conflict", "none", "unavailable"]
    refs: list[int]
    path: Literal["first", "second", "stop", "preserve", "restrain"]
    used_g: bool
    citations: list[ReadingSpan]
    message: str
