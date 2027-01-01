"""The client can express a preference. It cannot supply a URL or model configuration."""

from typing import Literal, Self

from pydantic import Field, model_validator

from app.schemas.contracts import Confirmation, Model
from app.schemas.library import Decision, Version

Task = Literal["text", "vision", "retrieval", "rerank"]
Choice = Literal["off", "local", "chatgpt", "deepseek", "api", "ocr", "embedding"]


class ModelChoiceSelection(Decision):
    choice: Choice


class Option(Model):
    key: Choice
    label: str
    model: str
    selectable: bool
    reason: str


class ModelChoiceItem(Model):
    task: Task
    title: str
    version: Version
    selected: Choice
    recommended: Choice
    needs_confirmation: bool
    options: list[Option]


class TaskChange(Model):
    task: Task
    version: Version
    choice: Choice


class ChoiceBatch(Confirmation):
    items: list[TaskChange] = Field(min_length=1, max_length=4)

    @model_validator(mode="after")
    def unique_tasks(self) -> Self:
        if len({item.task for item in self.items}) != len(self.items):
            raise ValueError("each task may appear only once")
        return self


class ModelChoiceCatalog(Model):
    revision: str
    schema_version: Literal["model.choices.v1"] = "model.choices.v1"
    advisory_only: Literal[True] = True
    items: list[ModelChoiceItem]


class SavedModelChoice(Model):
    task: Task
    selected: Choice
    label: str
    review: bool
    deferred: bool


class SavedModels(Model):
    schema_version: Literal["model.summary.v1"] = "model.summary.v1"
    items: list[SavedModelChoice]
