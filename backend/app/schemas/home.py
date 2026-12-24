"""One owner-scoped, read-only projection. IDs link to existing drill-down endpoints."""

from typing import Literal

from pydantic import Field

from app.schemas.briefs import IssueTime
from app.schemas.contracts import Model
from app.schemas.insights import Evidence, Preferences
from app.schemas.library import Identifier, Version
from app.schemas.organizer import Note


class Factor(Model):
    name: str
    points: int = Field(ge=0)
    possible: int = Field(gt=0)
    basis: str


class Assessment(Model):
    score: int = Field(ge=0, le=100)
    factors: list[Factor]
    reason: str
    exclusion: str = ""
    preference: Literal["prefer", "reduce", "neutral"] = "neutral"
    keyword: str


class Story(Model):
    evidence: Evidence
    note: Note | None
    model: str
    assessment: Assessment
    headline: str
    takeaway: str
    summary: str
    why: str
    check: str


class Finding(Model):
    id: Identifier
    version: Version
    title: str
    answer: str
    published_at: int
    tags: list[str]
    note: Note | None
    model: str
    favorite: bool


class Agenda(Model):
    id: Identifier
    name: str
    stage: str
    next_step: str
    due: str | None
    risk: str


class Home(Model):
    as_of: int
    daily_at: int | None
    demonstration: bool
    daily: list[Story]
    focus: list[Identifier]
    recommended: list[Identifier]
    findings: list[Finding]
    agenda: list[Agenda]
    history: list[IssueTime]
    preferences: Preferences
    threshold: int
    selected_day: str
    query_only: int
    excluded: int
    duplicates: int
    active_projects: int
    prepared: int
