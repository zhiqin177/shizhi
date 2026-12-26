"""Only the owner confirms a delivery or an incoming fragment. A browser cannot sign."""

from typing import Literal

from app.schemas.contracts import Model
from app.schemas.library import Consent, Decision, Identifier, Version
from app.schemas.skill_tasks import (
    ReceiptUpdate,
    SkillRole,
    TaskLocator,
    TaskPart,
    TaskTarget,
    TaskText,
)
from app.schemas.topic_review import Digest


class Dispatch(Decision):
    binding: Digest


class Release(Consent):
    binding: Digest


class Delivery(Model):
    schema_version: Literal["skill.delivery.v1"] = "skill.delivery.v1"
    task_id: Identifier
    version: Version
    role: SkillRole
    target: TaskTarget | None
    project_id: Identifier | None
    binding: Digest | None
    state: Literal["draft", "queued", "received"]
    instruction: str
    sent: Literal[False] = False
    notice: str


class Body(Model):
    part: TaskPart
    total: TaskPart | None
    quote: TaskText
    locator: TaskLocator


class Fragment(Body):
    id: Identifier
    task_id: Identifier
    binding: Digest


class Released(Model):
    duplicate: bool
    progress: ReceiptUpdate | None
