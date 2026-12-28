"""Only the owner confirms a delivery or an incoming fragment. A browser cannot sign."""

from typing import Literal, Self

from pydantic import model_validator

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


class Recipient(Model):
    role: SkillRole
    target: TaskTarget
    project_id: Identifier | None

    @model_validator(mode="after")
    def designated(self) -> Self:
        if (self.role == "orca") != bool(self.project_id):
            raise ValueError("Orca requires exactly one project")
        if default_target(self.target):
            raise ValueError("a dedicated local recipient is required")
        return self


def default_target(target: str) -> bool:
    key = target.casefold().replace("-", "").replace("_", "")
    return key in {
        "main",
        "default",
        "primary",
        "chat",
        "bot",
        "self",
        "grok",
        "grokbot",
        "mainbot",
        "defaultbot",
        "primarybot",
        "chatbot",
        "grokmain",
        "maingrokbot",
        "grokmainbot",
        "grokbotmain",
        "dailybot",
    }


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
