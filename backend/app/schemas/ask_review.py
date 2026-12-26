"""Explicit preview, confirmation and reread for one ordered evidence selection."""

from typing import Literal

from app.schemas.contracts import Model
from app.schemas.library import Consent, Identifier
from app.schemas.library_ask import Answer, Ask
from app.schemas.topic_review import Digest


class AskReviewPreview(Ask):
    schema_version: Literal["ask.review.v1"] = "ask.review.v1"
    provider: Literal["deepseek-flash"] = "deepseek-flash"
    answer: Answer
    instructions: str
    payload: str | None
    binding: Digest | None
    anchor: Digest
    eligible: bool


class AskReviewSubmit(Ask, Consent):
    binding: Digest
    anchor: Digest
    request_id: Identifier


class AskReviewResult(Model):
    schema_version: Literal["ask.review.v1"] = "ask.review.v1"
    request_id: Identifier
    status: Literal["pending", "done", "unavailable", "cancelled"]
    message: str
    answer: Answer | None = None
