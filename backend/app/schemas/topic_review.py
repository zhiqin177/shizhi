"""A preview binds exactly one report. Neither decisions nor quotes are client inputs."""

from typing import Annotated, Literal

from pydantic import StringConstraints

from app.schemas.contracts import Model
from app.schemas.library import Consent, Identifier, Version
from app.schemas.project_topics import RawText

Digest = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class Target(Model):
    project_id: Identifier
    project_version: Version
    entry_id: Identifier
    entry_version: Version


class Bound(Target):
    anchor: Digest
    binding: Digest


class Preview(Bound):
    schema_version: Literal["topics.review.v1"] = "topics.review.v1"
    provider: Literal["deepseek-flash"] = "deepseek-flash"
    report: RawText
    instructions: str
    eligible: bool


class Submit(Bound, Consent):
    request_id: Identifier


class Result(Target):
    schema_version: Literal["topics.review.v1"] = "topics.review.v1"
    request_id: Identifier
    status: Literal["pending", "accepted", "rejected", "unavailable", "cancelled"]
    message: str
