"""A one-shot, desktop-only API check. Never saves a draft or returns a response body."""

from typing import Literal

from pydantic import Field, StrictBool

from app.schemas.contracts import Model, SaveAPI
from app.schemas.library import Consent, Identifier
from app.schemas.qwen_voice import QwenChange
from app.schemas.voice import Revision


class Trial(Consent):
    request_id: Identifier
    accept_metered: StrictBool


class CompatibleTrial(Trial):
    kind: Literal["text", "models"]
    setup: SaveAPI


class QwenTrial(Trial):
    kind: Literal["qwen"]
    setup: QwenChange


class Checked(Model):
    schema_version: Literal["api.check.v1"] = "api.check.v1"
    revision: Revision
    kind: Literal["text", "models", "qwen"]
    models: list[str] = Field(max_length=4096)
    elapsed_ms: int = Field(ge=0)
