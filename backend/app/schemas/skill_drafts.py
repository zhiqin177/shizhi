"""A draft is inert prose. Only the server supplies the recipient and allowed scope."""

from typing import Annotated, Literal

from pydantic import Field, StrictBool, StringConstraints, field_validator

from app.schemas.contracts import Model
from app.schemas.library import Consent, Decision, Identifier, Version
from app.schemas.library_ask import Answer, Question
from app.schemas.skill_receiving import Delivery as Delivery
from app.schemas.skill_tasks import SkillView, TaskTarget

Key = Annotated[str, StringConstraints(min_length=1, max_length=40, pattern="^[a-z-]+$")]
PLAIN = r"^[^\x00-\x1f\x7f<>\u2028\u2029]+$"
Name = Annotated[str, StringConstraints(min_length=1, max_length=60, pattern=PLAIN)]
Brief = Annotated[str, StringConstraints(min_length=1, max_length=200, pattern=PLAIN)]
Text = Annotated[str, StringConstraints(min_length=1, max_length=360, pattern=PLAIN)]


class Fields(Model):
    name: Name
    description: Brief
    question: Text
    constraints: Text
    report_format: Text


class Content(Fields):
    skill: Key


class Create(Content, Consent):
    pass


class Update(Content, Decision):
    pass


class SkillDraftSwitch(Decision):
    enabled: StrictBool
    skill_version: Version | None = None


class Assist(Consent):
    skill: Key
    brief: Brief
    mode: Literal["template", "assistant"] = "template"
    skill_version: Version | None = None


class Proposal(Model):
    source: Literal["template", "assistant"]
    draft: Content
    notice: str
    saved: Literal[False] = False
    sent: Literal[False] = False


class Scope(Model):
    recipient: str
    scope: str
    limits: str


class Builtin(SkillView, Scope):
    description: str


class SkillDraftCard(Content, Scope):
    id: Identifier
    enabled: bool
    version: Version
    skill_enabled: bool
    skill_version: Version
    updated_at: int


class AuthoringOption(Model):
    state: Literal["ready", "off", "stale", "check", "blocked"]
    message: str


class SkillDraftCatalog(Model):
    schema_version: Literal["skill.library.v1"] = "skill.library.v1"
    builtin: list[Builtin]
    items: list[SkillDraftCard]
    total: int
    offset: int
    assistant_available: bool
    model_authoring: AuthoringOption | None = None


class BuiltinRecall(Decision):
    skill: Literal["research-recall"]
    question: Question


class BuiltinAnswer(Model):
    schema_version: Literal["skill.builtin.recall.v1"] = "skill.builtin.recall.v1"
    skill: Literal["research-recall"]
    version: Version
    sent: Literal[False] = False
    answer: Answer


PublicSkill = Literal["model-evaluation", "ai-products", "pm-practice", "open-technology"]


class PublicPreview(Decision):
    skill: PublicSkill
    subject: Annotated[str, StringConstraints(min_length=1, max_length=140, pattern=PLAIN)]
    public_only: StrictBool


class ProjectPreview(Decision):
    skill: Literal["project-progress"]
    project_id: Identifier
    project_version: Version


BuiltinPreviewRequest = Annotated[PublicPreview | ProjectPreview, Field(discriminator="skill")]


class BuiltinPreview(Scope):
    schema_version: Literal["skill.builtin.preview.v1"] = "skill.builtin.preview.v1"
    skill: PublicSkill | Literal["project-progress"]
    version: Version
    subject: str | None = None
    project_id: Identifier | None = None
    project_version: Version | None = None
    instruction: str
    sent: Literal[False] = False


class SkillLocalRecall(Decision):
    skill_version: Version
    question: Question


class SkillLocalResult(Model):
    schema_version: Literal["skill.recall.v1"] = "skill.recall.v1"
    id: Identifier
    version: Version
    skill_version: Version
    sent: Literal[False] = False
    answer: Answer


class SkillDraftPreviewRequest(Decision):
    project_id: Identifier | None = None
    project_version: Version | None = None


class SkillDraftPreview(Scope):
    id: Identifier
    version: Version
    instruction: str
    sent: Literal[False] = False


class DeliveryDraft(Decision):
    """The browser selects an installed route. All prose comes from the saved row."""

    skill_version: Version
    role: Literal["specialist", "orca"]
    target: TaskTarget
    public_only: StrictBool
    project_id: Identifier | None = None
    project_version: Version | None = None

    @field_validator("role", "target", "project_id", mode="before")
    @classmethod
    def exact_address(cls, value):
        if isinstance(value, str) and value != value.strip():
            raise ValueError("exact recipient required")
        return value
