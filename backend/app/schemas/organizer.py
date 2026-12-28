"""Local-only organizer contracts. Free text is never an input to a dispatch API."""

from typing import Annotated, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from app.schemas.contracts import Fault, Material, Model, Provider, Reference, State, Usage
from app.schemas.library import Identifier, Version

Line = Annotated[str, StringConstraints(min_length=1, max_length=180, pattern=r"^[^\x00-\x1f]+$")]
Lens = Literal["announcement", "benchmark", "feedback", "practice", "research", "lead", "noise"]


class Selection(Model):
    source: Literal["article", "research"]
    id: Identifier
    version: Version


class Preview(Model):
    items: list[Selection] = Field(min_length=1, max_length=10)

    @model_validator(mode="after")
    def unique(self) -> Self:
        if len({(item.source, item.id) for item in self.items}) != len(self.items):
            raise ValueError("duplicate selection")
        return self


class Note(Model):
    ref: Reference
    lens: Lens
    theme: str = Field(min_length=1, max_length=20)
    headline: str = Field(min_length=1, max_length=60)
    summary: Line
    why: Line
    check: Line
    quote: Line


class Notes(Model):
    items: list[Note] = Field(min_length=1, max_length=10)


class RunView(Model):
    id: Identifier
    state: State
    revision: Identifier
    target: Literal["ChatGPT · Codex"] = "ChatGPT · Codex"
    provider: Provider = Provider.CHATGPT
    model: str
    created_at: int
    approved_at: int | None
    finished_at: int | None
    materials: list[Material]
    summary: Notes | None
    usage: Usage
    error: Fault | None
    can_confirm: bool


class DailySelection(Selection):
    source: Literal["article"]


class DailyPreview(Preview):
    items: list[DailySelection] = Field(min_length=1, max_length=10)


class DailySource(DailySelection):
    ref: Reference
    title: str


class DailyRun(RunView):
    """Original identities are local navigation data, never model input."""

    schema_version: Literal["home.organizer.v1"] = "home.organizer.v1"
    sources: list[DailySource] = Field(max_length=10)


class Latest(Model):
    latest: DailyRun | None


class Trial(Model):
    question: str = Field(min_length=1, max_length=500)
    answers: list[Annotated[str, StringConstraints(max_length=800)]] = Field(
        default_factory=list, max_length=4
    )


class Verdict(Model):
    state: Literal["filtered", "searchable", "paired"]
    reason: str
    title: str = ""
    answer: str = ""
