"""Versioned local OCR result. Coordinates refer to the complete PNG, not a crop."""

from typing import Annotated, Literal, Self

from pydantic import Field, StrictFloat, StrictInt, StringConstraints, model_validator

from app.schemas.contracts import Model
from app.schemas.library import Decision, Identifier, Version
from app.schemas.reading import FigureBinding, Passage

Unit = Annotated[StrictFloat, Field(ge=0, le=1, allow_inf_nan=False)]
Dimension = Annotated[StrictInt, Field(ge=100, le=4096)]


class Request(Decision):
    pin_version: Version


class Box(Model):
    text: Annotated[str, StringConstraints(min_length=1, max_length=1024)]
    confidence: Unit
    rect: tuple[Unit, Unit, Unit, Unit]

    @model_validator(mode="after")
    def inside(self) -> Self:
        x, y, w, h = self.rect
        if w <= 0 or h <= 0 or x + w > 1 or y + h > 1:
            raise ValueError("invalid rectangle")
        return self


class FigureTextResult(Model):
    engine: Literal["Apple Vision"]
    revision: Literal[3]
    width: Dimension
    height: Dimension
    boxes: list[Box] = Field(max_length=256)


class Text(FigureBinding):
    schema_version: Literal["reading.figure.text.v1"] = "reading.figure.text.v1"
    pin_id: Identifier
    pin_version: Version
    figure_id: Identifier
    version: Version
    reference: Passage
    current_version: Version
    status: Literal["recognized", "empty", "unavailable"]
    message: str
    result: FigureTextResult | None
