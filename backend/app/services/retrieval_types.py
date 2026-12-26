"""Small immutable values passed between local search stages. No database handles."""

from dataclasses import dataclass, field
from typing import Literal

Intent = Literal["lookup", "fact", "method", "outline", "decision", "history"]
PassageKind = Literal["result", "plan", "discussion", "missing"]


@dataclass(frozen=True, slots=True)
class Plan:
    """Require every literal and at least one alternative from each concept group."""

    query: str = field(repr=False)
    intent: Intent = "lookup"
    groups: tuple[tuple[str, ...], ...] = field(default=(), repr=False)
    must: tuple[str, ...] = field(default=(), repr=False)
    clarify: str = field(default="", repr=False)


@dataclass(frozen=True, slots=True)
class Passage:
    """A half-open character range in the effective text. (0, 0) makes no body claim."""

    start: int
    end: int
    score: float
    kind: PassageKind
    fold: str = ""
    related: bool = False
    # A known misattribution is not a title-only navigational match.
    rejected: bool = False
