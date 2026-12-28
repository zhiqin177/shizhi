"""Desktop-only single-question interpretation. No provider or raw excerpt in a request."""

from typing import Annotated, Literal, Self

from pydantic import Field, StrictBool, StrictInt, StringConstraints, field_validator, model_validator

from app.schemas.companion import Digest
from app.schemas.contracts import Model
from app.schemas.library import Consent, Identifier, Version
from app.schemas.library_ask import Question
from app.schemas.project_topics import Position, RawText


class CompanionTurn(Model):
    kind: Literal["turn"]
    session_version: Version
    dialogue_id: Identifier
    dialogue_version: Version
    turn_id: Identifier
    number: Version
    entry_version: Version


class CompanionLookup(Model):
    kind: Literal["library"]
    question: Question
    items: list[Position] = Field(min_length=1, max_length=6)
    selected: list[Annotated[StrictInt, Field(ge=0, le=5)]] = Field(min_length=1, max_length=6)

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.selected != sorted(set(self.selected)) or self.selected[-1] >= len(self.items):
            raise ValueError("select existing references in their original order")
        return self


class CompanionIntent(Model):
    source: Annotated[CompanionTurn | CompanionLookup, Field(discriminator="kind")]


class CompanionInput(Model):
    ref: Annotated[str, StringConstraints(pattern=r"^Q$|^E[1-6]$", strip_whitespace=False)]
    text: RawText


class CompanionTicket(Model):
    id: Identifier
    binding: Digest


class CompanionPreview(CompanionTicket):
    schema_version: Literal["companion.model.v1"] = "companion.model.v1"
    provider: Literal["chatgpt", "deepseek", "api"]
    target: str
    model: str
    metered: StrictBool
    max_calls: Literal[1] = 1
    max_output_tokens: StrictInt | None
    expires_at: StrictInt
    instruction: str
    materials: list[CompanionInput] = Field(min_length=2, max_length=7)


class CompanionConfirm(CompanionTicket, Consent):
    public_only: Literal[True]
    accept_metered: StrictBool

    @field_validator("public_only", mode="before")
    @classmethod
    def public_consent(cls, value):
        if value is not True:
            raise ValueError("explicit public-content confirmation required")
        return True


class CompanionCancel(CompanionTicket, Consent):
    pass


class CompanionCitation(Model):
    ref: Annotated[str, StringConstraints(pattern=r"^E[1-6]$", strip_whitespace=False)]
    quote: RawText


class CompanionInterpretation(Model):
    answer: Annotated[str, StringConstraints(strip_whitespace=False, max_length=400)]
    citations: list[CompanionCitation] = Field(max_length=6)


class CompanionResult(CompanionTicket):
    schema_version: Literal["companion.model.v1"] = "companion.model.v1"
    status: Literal["pending", "done", "unsupported", "failed", "cancelled"]
    interpretation: CompanionInterpretation | None = None
