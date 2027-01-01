"""The input dock accepts opaque server references, never arbitrary routes, system prompts or tools."""

from typing import Annotated, Literal

from pydantic import Field, StrictBool, StringConstraints

from app.schemas.companion import Digest
from app.schemas.companion_model import CompanionInput
from app.schemas.contracts import Model, Provider
from app.schemas.library import Consent, Identifier, Version
from app.schemas.library_ask import Answer, Question
from app.schemas.model_hub import ModelID, Service
from app.schemas.skill_drafts import Key
from app.schemas.voice import Revision


class ComposerModel(Model):
    provider: Provider
    label: str
    model: str
    target: str
    ready: StrictBool
    metered: StrictBool
    reason: str


class ComposerSkillRef(Model):
    skill: Key
    version: Version
    draft_id: Identifier | None = None
    draft_version: Version | None = None


class ComposerSkill(ComposerSkillRef):
    name: str
    enabled: StrictBool
    route: Literal["local", "specialist", "orca"]
    scope: str
    fixed_question: str | None = None


class ComposerOptions(Model):
    schema_version: Literal["companion.input.v1"] = "companion.input.v1"
    revision: Digest
    models: list[ComposerModel]
    skills: list[ComposerSkill]
    more_skills: StrictBool


class ComposerRef(Model):
    id: Identifier
    version: Version


class ComposerItem(ComposerRef):
    label: str


class ComposerSources(Model):
    items: list[ComposerItem]
    more: StrictBool


class ComposerUpload(Model):
    filename: Annotated[str, StringConstraints(min_length=1, max_length=240, strip_whitespace=False)]
    content: str = Field(min_length=1, max_length=6990508, repr=False)


class ComposerFile(Model):
    id: Identifier
    filename: str
    size: int
    expires_at: int


class ComposerRemove(Consent):
    id: Identifier


class ComposerReleased(Model):
    removed: Literal[True] = True


class ComposerOrder(Model):
    """An explicit destination for this attachment only. No implicit third party."""

    task: Literal["retrieval", "rerank"]
    service: Service
    model: ModelID
    target: str = Field(min_length=1, max_length=384)
    revision: Revision


class ComposerDraft(Model):
    revision: Digest
    provider: Provider
    question: Question
    pin: ComposerRef | None = None
    project: ComposerRef | None = None
    attachment: Identifier | None = None
    skill: ComposerSkillRef | None = None
    order: ComposerOrder | None = None


class ComposerPreview(Model):
    id: Identifier
    binding: Digest
    expires_at: int
    destination: ComposerModel
    quotes: list[CompanionInput] = Field(max_length=6)
    instruction: str
    partial: StrictBool


class ComposerSend(Consent):
    draft: ComposerDraft
    id: Identifier
    expires_at: int = Field(strict=True, ge=1, le=2**53 - 1)
    binding: Digest
    accept_metered: StrictBool
    public_only: StrictBool
    accept_order_metered: StrictBool = False


class ComposerAnswer(Model):
    answer: Annotated[str, StringConstraints(max_length=400, strip_whitespace=False)]


class ComposerResponse(Model):
    id: Identifier
    provider: Provider
    model: str
    kind: Literal["general", "grounded", "insufficient", "local", "skill", "research", "project"]
    answer: str
    quotes: list[CompanionInput] = Field(max_length=6)
    partial: StrictBool
    lookup: Answer | None = None
