"""Only exact offsets are accepted. The server supplies the quote and caption."""

from typing import Annotated, Literal

from pydantic import Field, StrictInt, StringConstraints

from app.schemas.contracts import Model
from app.schemas.library import Consent, Decision, Identifier, Version
from app.schemas.project_topics import Position, RawText, ReferenceQuery

Bounds = tuple[StrictInt, StrictInt]
Rect = tuple[StrictInt, StrictInt, StrictInt, StrictInt]
Untrimmed = Annotated[str, StringConstraints(strip_whitespace=False)]
Passage = ReferenceQuery | Position


class PinCreate(Consent):
    reference: Passage
    selection_utf16: Bounds | None = None
    expected_quote: RawText | None = None


class PinBinding(Model):
    reference: Passage
    selection: Bounds


class ReadingSpan(Model):
    start: StrictInt
    end: StrictInt
    utf16_start: StrictInt
    utf16_end: StrictInt
    quote: RawText
    before: Untrimmed
    after: Untrimmed


class ReadingCard(Model):
    id: Identifier
    version: Version
    created_at: int


class PinView(ReadingCard):
    schema_version: Literal["reading.v1"] = "reading.v1"
    reference: Passage
    current_version: Version
    kind: Literal["original", "manual"]
    span: ReadingSpan
    figures: list[ReadingCard]


class AttachFigure(Decision):
    filename: Untrimmed
    mime: Literal["image/png"]
    content: Untrimmed
    rect: Rect
    caption_range: Bounds | None = None
    expected_caption: RawText | None = None


class FigureBinding(Model):
    rect: Rect
    caption_range: Bounds | None
    width: StrictInt = Field(gt=0, le=4096)
    height: StrictInt = Field(gt=0, le=4096)
    sha256: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]


class FigureView(ReadingCard, FigureBinding):
    schema_version: Literal["reading.figure.v1"] = "reading.figure.v1"
    association: Literal["user_confirmed"] = "user_confirmed"
    caption: RawText | None
    pin: PinView
    mime: Literal["image/png"] = "image/png"
    content: str


class RemoveFigure(Decision):
    pin_version: Version


class Translate(Decision):
    binding: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    request_id: Identifier


class TranslationBase(Model):
    schema_version: Literal["reading.translation.v1"] = "reading.translation.v1"
    pin_id: Identifier
    version: Version
    source: ReadingSpan
    sentences: list[Untrimmed]
    binding: str
    provider: Literal["deepseek-flash"] = "deepseek-flash"


class TranslationPreview(TranslationBase):
    eligible: bool
    max_calls: Literal[1] = 1


class TranslationView(TranslationBase):
    request_id: Identifier
    status: Literal["pending", "done", "unavailable", "cancelled"]
    translations: list[Untrimmed]
    message: str
