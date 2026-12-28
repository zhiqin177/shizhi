"""Local voice input is a separate grant, never a phone or provider permission."""

from typing import Annotated, Literal

from pydantic import Field, StrictBool, StringConstraints

from app.schemas.contracts import Model
from app.schemas.library import Consent

Revision = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")]


class VoiceSetting(Model):
    schema_version: Literal["voice.local.v1"] = "voice.local.v1"
    revision: Revision
    enabled: StrictBool


class VoiceRequest(Consent):
    revision: Revision


class SaveVoice(VoiceRequest):
    enabled: StrictBool


class Recording(VoiceRequest):
    # 16 kHz mono, 16-bit, 20 seconds + one fixed length WAV header.
    wav: str = Field(min_length=64, max_length=853392, repr=False)


class VoiceReady(Model):
    engine: Literal["mac-local"] = "mac-local"
    revision: Revision


class Transcript(VoiceReady):
    text: str = Field(min_length=1, max_length=1024, repr=False)
