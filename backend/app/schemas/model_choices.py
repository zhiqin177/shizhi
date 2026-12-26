"""The client can express a preference. It cannot supply a URL or model configuration."""

from typing import Literal

from app.schemas.contracts import Model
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


class ModelChoiceCatalog(Model):
    schema_version: Literal["model.choices.v1"] = "model.choices.v1"
    advisory_only: Literal[True] = True
    items: list[ModelChoiceItem]
