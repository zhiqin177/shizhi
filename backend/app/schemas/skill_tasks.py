"""An inbound fragment never chooses a route or changes a setting."""

from typing import Annotated, Literal

from pydantic import Field, StrictBool, StrictInt, StringConstraints

from app.schemas.contracts import Model
from app.schemas.library import Consent, Decision, Identifier

SkillRole = Literal["specialist", "coordinator", "orca"]
TaskTarget = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{3,80}$")]
TaskPart = Annotated[StrictInt, Field(ge=1, le=10000)]
TaskText = Annotated[str, StringConstraints(strip_whitespace=False, min_length=1, max_length=65536)]
TaskLocator = Annotated[str, StringConstraints(strip_whitespace=False, min_length=1, max_length=512)]


class SkillSwitch(Decision):
    enabled: StrictBool


class SkillView(Model):
    skill: str
    title: str
    enabled: bool
    version: int
    uses: int
    route: Literal["local", "specialist", "orca"]


class PrepareSkill(Decision):
    skill: str = Field(max_length=40)
    role: SkillRole
    target: TaskTarget | None = None
    project_id: Identifier | None = None
    project_version: Annotated[StrictInt, Field(ge=1)] | None = None
    focus: Literal["progress", "stage", "risk", "gap", "next_step"] | None = None
    subject: Annotated[str, StringConstraints(pattern=r"^[^\x00-\x1f]+$", max_length=140)] | None = None
    public_only: StrictBool = False


class TaskCard(Model):
    id: Identifier
    skill: str
    role: SkillRole
    target: str | None
    project_id: Identifier | None
    version: int
    state: Literal["draft", "queued"]
    sent: Literal[False] = False
    notice: str


class TaskPreview(TaskCard):
    instruction: str


class TaskQueueRequest(Decision):
    target: TaskTarget
    role: SkillRole
    project_id: Identifier | None = None


class TaskFragment(Consent):
    task_id: Identifier
    role: SkillRole
    target: TaskTarget
    project_id: Identifier | None = None
    part: TaskPart
    total: TaskPart | None
    quote: TaskText
    locator: TaskLocator


class ReceiptProgress(Model):
    received: int
    total: int | None
    missing: list[int]
    missing_count: int
    conflicts: int
    conflict_parts: list[int]
    complete: bool
    after: int
    next_after: int | None
    version: int


class ReceiptUpdate(ReceiptProgress):
    conflict: bool
    duplicate: bool


class ReceiptDetail(Model):
    part: int
    quote: TaskText
    locator: TaskLocator


class DisputedReceipt(Model):
    total: int | None
    quote: TaskText
    locator: TaskLocator


class ReceiptDispute(Model):
    version: int
    part: int
    original: DisputedReceipt | None
    incoming: DisputedReceipt


class ReceiptDecision(Decision):
    choice: Literal["original", "incoming"]
