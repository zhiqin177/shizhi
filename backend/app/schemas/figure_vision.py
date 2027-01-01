"""One separate public PNG. No source reference, path, URL or free-form prompt."""

from typing import Annotated, Literal, Self

from pydantic import Field, StrictBool, StrictInt, StringConstraints, model_validator

from app.schemas.contracts import Model
from app.schemas.library import Consent
from app.schemas.model_hub import ModelID, Service, Ticket
from app.schemas.voice import Revision
from app.tools.reading_png import MAX_BASE64


class FigureVisionTarget(Model):
    service: Service
    model: ModelID
    config_revision: Revision


class FigureVisionPreview(FigureVisionTarget):
    mime: Literal["image/png"]
    content: Annotated[
        str,
        StringConstraints(strip_whitespace=False, min_length=1, max_length=MAX_BASE64),
        Field(repr=False),
    ]


class FigureVisionConfirm(FigureVisionPreview, Consent):
    revision: Revision
    sha256: Ticket
    ticket: Ticket
    public_only: StrictBool
    accept_metered: StrictBool

    @model_validator(mode="after")
    def permissions(self) -> Self:
        if not self.public_only or not self.accept_metered:
            raise ValueError("public image and one charge must both be confirmed")
        return self


class FigureVisionBinding(FigureVisionTarget):
    revision: Revision
    base_url: str = Field(min_length=1, max_length=384)
    sha256: Ticket
    width: StrictInt = Field(gt=0, le=4096)
    height: StrictInt = Field(gt=0, le=4096)


class FigureVisionOffer(FigureVisionBinding):
    schema_version: Literal["reading.vision.preview.v1"] = "reading.vision.preview.v1"
    ticket: Ticket
    metered: Literal[True] = True


class FigureVisionResult(FigureVisionBinding):
    schema_version: Literal["reading.vision.v1"] = "reading.vision.v1"
    text: str = Field(min_length=1, max_length=2048)
