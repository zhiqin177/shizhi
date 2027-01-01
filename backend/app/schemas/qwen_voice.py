from typing import Literal

from pydantic import Field, SecretStr, StrictBool

from app.schemas.contracts import Model
from app.schemas.library import Consent
from app.schemas.model_hub import ModelID, Service
from app.schemas.voice import Revision

Kind = Literal["transcribe", "speak"]


class QwenSetting(Model):
    schema_version: Literal["voice.qwen.v1"] = "voice.qwen.v1"
    model: Literal["qwen-audio-3.1-realtime-plus"] = "qwen-audio-3.1-realtime-plus"
    revision: Revision
    enabled: StrictBool
    has_key: StrictBool
    metered: StrictBool


class QwenChange(Consent):
    revision: Revision
    enabled: StrictBool
    key: SecretStr = SecretStr("")
    clear: StrictBool = False


class VoiceOutput(Model):
    schema_version: Literal["voice.output.v1"] = "voice.output.v1"
    service: Service | Literal["local"]
    model: ModelID
    target: str = Field(max_length=384)
    legacy: StrictBool
    revision: Revision


class QwenPreview(Model):
    revision: Revision
    output: VoiceOutput | None = None
    kind: Kind
    microphone: Revision | None = None
    text: str = Field(default="", max_length=360, repr=False)
    wav: str = Field(default="", max_length=853392, repr=False)


class QwenOffer(Model):
    id: Revision
    kind: Kind
    revision: Revision
    milliseconds: int = Field(ge=0, le=20000)
    text: str = Field(max_length=360, repr=False)


class QwenTicket(Model):
    id: Revision


class QwenAccept(QwenTicket, Consent):
    accept_metered: StrictBool


class QwenOutput(Model):
    kind: Kind
    id: Revision
    transcript: str = Field(default="", max_length=1024, repr=False)
    audio: str = Field(default="", max_length=6400000, repr=False)


class QwenCancelled(Model):
    cancelled: Literal[True] = True
