"""The local read-only search contract. The original library cards stay unchanged."""

from typing import Annotated, Literal, Self

from pydantic import Field, PrivateAttr, StrictBool, StrictInt, StringConstraints, model_validator

from app.schemas.contracts import Model
from app.schemas.library import EntryEvidence, EntryKind, Identifier, OriginKind, Version
from app.services.retrieval_types import Intent, PassageKind


class Filters(Model):
    category: EntryKind | None = None
    source: OriginKind | None = None
    project_id: Identifier | None = None
    tag: Annotated[str, StringConstraints(strip_whitespace=False, max_length=32)] = ""
    favorite: StrictBool = False
    missing: StrictBool = False
    offset: StrictInt = Field(default=0, ge=0, le=1_000_000)
    limit: StrictInt = Field(default=30, ge=1, le=100)


class Retrieve(Filters):
    q: Annotated[
        str,
        StringConstraints(
            strip_whitespace=False, min_length=1, max_length=140, pattern=r"^[^\x00-\x1f]+$"
        ),
    ]
    entry_id: Identifier | None = None
    version: Version | None = None
    edition_id: Identifier | None = None

    @model_validator(mode="after")
    def explicit_scope(self) -> Self:
        if not self.q.strip():
            raise ValueError("missing question")
        if (self.entry_id is None) != (self.version is None):
            raise ValueError("a selected entry requires its version")
        if self.edition_id is not None and self.entry_id is None:
            raise ValueError("an edition requires a selected entry")
        return self


class Choice(Model):
    entry_id: Identifier
    version: Version
    title: str


class Hit(Model):
    id: Identifier
    version: Version
    title: str
    edition_id: Identifier | None
    # Offsets refer to the original API text. Trimming the slice invalidates them.
    quote: Annotated[str, StringConstraints(strip_whitespace=False, max_length=320)]
    start: int = Field(ge=0)
    end: int = Field(ge=0)
    kind: PassageKind
    match: Literal["literal", "semantic", "both", "locator", "related"]
    evidence: EntryEvidence
    folded_ids: list[Identifier]


class Retrieved(Model):
    # Completeness spans the whole request even on page two. These internal
    # references never appear in the response, logs or generated API schema.
    _proofs: set[tuple[str, int, str]] = PrivateAttr(default_factory=set)

    status: Literal["ok", "clarify", "empty", "no_evidence"]
    intent: Intent
    clarify: str = ""
    choices: list[Choice] = Field(default_factory=list)
    total: int = Field(ge=0)
    offset: int = Field(ge=0)
    items: list[Hit] = Field(default_factory=list)
