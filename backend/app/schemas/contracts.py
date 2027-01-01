from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    SecretStr,
    StringConstraints,
    field_validator,
    model_validator,
)


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Provider(StrEnum):
    LOCAL = "local"
    CHATGPT = "chatgpt"
    DEEPSEEK = "deepseek"
    API = "api"


class Category(StrEnum):
    PUBLIC = "public"
    RESEARCH = "research"
    PROJECT = "project"


class State(StrEnum):
    LOCAL = "local"
    WAITING = "waiting"
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FALLBACK = "fallback"


class Fault(Model):
    code: str
    message: str


class ErrorBody(Model):
    error: Fault


class Health(Model):
    status: Literal["ok"] = "ok"


class Login(Model):
    invite_code: SecretStr = Field(min_length=1, max_length=160)


class SessionInfo(Model):
    authenticated: bool


class Endpoint(Model):
    base_url: str = Field(min_length=1, max_length=384)
    model: str = Field(min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._:/@+-]*$")


class SaveAPI(Endpoint):
    revision: str = Field(min_length=1, max_length=80)
    api_key: SecretStr | None = Field(default=None, min_length=5, max_length=1024)
    enabled: bool = Field(strict=True)

    @field_validator("api_key")
    @classmethod
    def printable(cls, key):
        if key is not None:
            text = key.get_secret_value()
            if any(not 33 <= ord(ch) <= 126 or ch in "'\"\\" for ch in text):
                raise ValueError("invalid key")
        return key


class Confirmation(Model):
    revision: str = Field(min_length=1, max_length=80)
    confirm: Literal[True]

    @field_validator("confirm", mode="before")
    @classmethod
    def explicit_consent(cls, value):
        if value is not True:
            raise ValueError("explicit confirmation required")
        return True


class ClearAPI(Confirmation):
    pass


class SetMetered(Confirmation):
    """Controls eligibility only. No task can spend under this consent."""

    enabled: bool = Field(strict=True)


class SettingsView(Model):
    # Internal purpose-specific bindings. Never expose a credential-derived token.
    _api_binding: str = PrivateAttr(default="")
    _qwen_binding: str = PrivateAttr(default="")
    revision: str
    base_url: str
    model: str
    has_key: bool
    enabled: bool
    metered_allowed: bool
    chatgpt_model: str
    deepseek_model: str


class Window(Model):
    minutes: int = Field(ge=1)
    used_percent: float = Field(ge=0, le=100)
    resets_at: int | None = Field(default=None, gt=0, le=253402300799)


class Wallet(Model):
    kind: Literal["recharge", "bonus"]
    currency: Literal["CNY", "USD"]
    balance: str = Field(pattern=r"^-?\d{1,12}\.\d{2}$")


class Account(Model):
    provider: Literal["chatgpt", "deepseek"]
    installed: bool
    authenticated: bool | None = None
    plan: str | None = None
    model: str | None = None
    state: Literal[
        "missing", "signed_out", "unknown", "available", "exhausted", "metered", "other_auth"
    ]
    windows: list[Window] = Field(default_factory=list)
    wallets: list[Wallet] = Field(default_factory=list)
    checked_at: datetime
    detail: str
    version: str | None = None


class Accounts(Model):
    chatgpt: Account
    deepseek: Account


class Example(Model):
    id: str
    category: Category
    title: str
    note: str


class Material(Model):
    ref: str
    category: Category
    text: str


class NewJob(Model):
    provider: Provider
    preference_version: int | None = Field(default=None, strict=True, ge=1, le=2**53 - 1)
    categories: list[Category] = Field(default_factory=list, max_length=3)
    purpose: Literal["summary", "connection"] = "summary"
    label: str = Field(
        default="材料预览", min_length=1, max_length=64, pattern=r"^[\w\u4e00-\u9fff .·（）()《》\-]+$"
    )

    @model_validator(mode="after")
    def check(self):
        if len(set(self.categories)) != len(self.categories):
            raise ValueError("duplicate categories")
        if self.purpose == "connection" and (
            self.categories or self.provider == Provider.LOCAL or self.preference_version is not None
        ):
            raise ValueError("connection carries no categories")
        return self


class ConfirmJob(Confirmation):
    accept_metered: bool = Field(default=False, strict=True)


ShortText = Annotated[str, StringConstraints(min_length=1, max_length=440)]
Reference = Annotated[str, StringConstraints(pattern=r"^[A-Z][0-9]{1,2}$")]


class Point(Model):
    text: ShortText
    refs: list[Reference] = Field(min_length=1, max_length=12)


class Summary(Model):
    items: list[Point] = Field(min_length=1, max_length=25)


class Usage(Model):
    model_config = ConfigDict(validate_assignment=True, strict=True)
    attempted: bool = False
    warnings: int = Field(default=0, ge=0)
    input_tokens: int | None = Field(default=None, ge=0, le=10**10)
    output_tokens: int | None = Field(default=None, ge=0, le=10**10)
    elapsed_ms: int = Field(default=0, ge=0)
    first_ms: int | None = Field(default=None, ge=0, le=10**7)
    retries: int = Field(default=0, ge=0)
    request_id: str | None = Field(default=None, max_length=128, pattern=r"^[a-zA-Z0-9_-]+$")
    structure: Literal["unchecked", "valid", "invalid", "omissions"] = "unchecked"


class JobView(Model):
    id: str
    label: str
    provider: Provider
    purpose: Literal["summary", "connection"]
    state: State
    created_at: int
    revision: str
    target: str
    model: str
    categories: list[Category]
    materials: list[Material]
    skipped: list[str]
    local: list[Point]
    summary: Summary | None
    usage: Usage
    error: Fault | None
    can_confirm: bool


class JobList(Model):
    jobs: list[JobView]
