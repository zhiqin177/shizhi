"""Desktop settings. A catalog entry, a successful trial, and a task are distinct."""

import re
from typing import Annotated, Literal, Self

from pydantic import Field, SecretStr, StrictBool, StringConstraints, field_validator, model_validator

from app.schemas.contracts import Model
from app.schemas.library import Consent, Identifier
from app.schemas.voice import Revision

Service = Annotated[str, StringConstraints(pattern=r"^(s_[0-9a-f]{32}|aihubmix|bailian|ark|custom)$")]
Task = Literal["chat", "text", "vision", "retrieval", "rerank", "voice_input", "voice_output"]
ModelID = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9.:/@_+-]{0,127}$")]
Ticket = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]


class HubEntry(Model):
    id: ModelID
    tasks: list[Task]
    verified: list[Task] = Field(default_factory=list)
    denied: list[Task] = Field(default_factory=list)
    manual: StrictBool = False
    extra: list[Task] = Field(default_factory=list)

    @model_validator(mode="after")
    def capabilities(self) -> Self:
        if (
            len(set(self.tasks)) != len(self.tasks)
            or len(set(self.verified + self.denied)) != len(self.verified) + len(self.denied)
            or len(set(self.extra)) != len(self.extra)
            or (self.manual and self.extra)
            or not set(self.verified + self.denied + self.extra).issubset(self.tasks)
        ):
            raise ValueError("invalid capabilities")
        return self


class ServiceView(Model):
    id: Service
    name: str
    base_url: str
    has_key: bool
    enabled: bool
    models: list[HubEntry] = Field(max_length=4160)


class LocalOption(Model):
    id: ModelID
    label: str
    selectable: bool


class HubSelection(Model):
    task: Task
    service: Service | Literal["local"]
    model: ModelID


class Selected(HubSelection):
    local_options: list[LocalOption]
    fallback: bool


class Hub(Model):
    schema_version: Literal["model.hub.v1"] = "model.hub.v1"
    revision: Revision
    config_revision: Revision
    metered_allowed: bool
    services: list[ServiceView]
    tasks: list[Selected]


class Catalog(Model):
    schema_version: Literal["model.catalog.v1"] = "model.catalog.v1"
    revision: Revision
    service: Service
    models: list[HubEntry]
    ticket: Ticket


class HubAction(Consent):
    revision: Revision


class Draft(HubAction):
    service: Service
    base_url: str = Field(max_length=384)
    name: str | None = Field(
        default=None, max_length=48, pattern=r"^[A-Za-z0-9\u4e00-\u9fff ._+()（）·-]*$"
    )
    api_key: SecretStr = Field(max_length=1024, repr=False)

    @field_validator("api_key")
    @classmethod
    def valid_key(cls, key):
        value = key.get_secret_value()
        if value and (
            len(value) < 5 or not re.fullmatch(r"[!-~]+", value) or any(c in value for c in "'\"\\")
        ):
            raise ValueError("invalid credential")
        return key


class HubManual(Model):
    id: ModelID
    task: Task


class SaveService(Draft):
    enabled: StrictBool
    clear: StrictBool
    ticket: Ticket | None = None
    manual: list[HubManual] | None = Field(default=None, max_length=64)

    @model_validator(mode="after")
    def distinct(self) -> Self:
        if self.clear and (
            self.ticket or self.manual or self.enabled or self.api_key.get_secret_value()
        ):
            raise ValueError("clear requires an explicit, separate operation")
        if self.manual and (len({(p.id, p.task) for p in self.manual}) != len(self.manual)):
            raise ValueError("manual selection requires unique custom model tasks")
        return self


class Verify(HubAction):
    request_id: Identifier
    accept_metered: StrictBool
    service: Service
    model: ModelID
    task: Task


class SaveChoices(HubAction):
    items: list[HubSelection] = Field(min_length=1, max_length=7)

    @field_validator("items")
    @classmethod
    def distinct_tasks(cls, items):
        if len({item.task for item in items}) != len(items):
            raise ValueError("choose each task once")
        return items
