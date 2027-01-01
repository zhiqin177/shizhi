"""Choosing a speech model never grants microphone or billing access."""

from typing import Annotated, Literal

from pydantic import Field, StrictBool, StringConstraints

from app.schemas.contracts import Model
from app.schemas.library import Consent, Identifier
from app.schemas.model_choices import ChoiceBatch
from app.schemas.voice import Recording, Revision

Engine = Literal["local", "qwen", "api"]
ModelName = Annotated[str, StringConstraints(max_length=128, pattern=r"^[A-Za-z0-9.:/@_+-]*$")]


class VoiceInputPreference(Model):
    schema_version: Literal["voice.input.v1"] = "voice.input.v1"
    revision: Revision
    preferred: Engine
    model: ModelName
    verified_revision: Revision | None = None


class VoiceInput(Model):
    schema_version: Literal["voice.input.v1"] = "voice.input.v1"
    revision: Revision
    config_revision: Revision
    preferred: Engine
    effective: Engine
    model: ModelName
    api_model: ModelName
    api_target: str
    api_ready: StrictBool
    qwen_ready: StrictBool
    metered_allowed: StrictBool
    verified: StrictBool


class VoiceInputChange(Consent):
    choices: ChoiceBatch | None = None
    revision: Revision
    config_revision: Revision
    preferred: Engine
    model: ModelName = ""
    accept_metered: StrictBool
    request_id: Identifier


class Dictation(Recording):
    selection: Revision
    config_revision: Revision
    engine: Literal["qwen", "api"]
    model: ModelName
    accept_metered: StrictBool
    request_id: Identifier


class Dictated(Model):
    revision: Revision
    selection: Revision
    config_revision: Revision
    engine: Engine
    model: ModelName
    text: str = Field(min_length=1, max_length=1024, repr=False)
    fallback: StrictBool
