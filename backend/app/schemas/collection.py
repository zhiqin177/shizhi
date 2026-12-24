"""Explicit per-source plans shared by the schedule preview and the collector."""

from typing import Annotated, Literal, Self

from pydantic import Field, StrictInt, StringConstraints, TypeAdapter, model_validator

from app.schemas.contracts import Model

Weekday = Annotated[StrictInt, Field(ge=1, le=7)]
WallTime = Annotated[str, StringConstraints(strict=True, pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")]


class Manual(Model):
    mode: Literal["manual"]


class Interval(Model):
    mode: Literal["interval"]
    hours: StrictInt = Field(ge=1, le=9999)


class Fixed(Model):
    mode: Literal["fixed"]
    days: list[Weekday] = Field(min_length=1, max_length=7)
    times: list[WallTime] = Field(min_length=1, max_length=1440)

    @model_validator(mode="after")
    def canonical(self) -> Self:
        if len(set(self.days)) != len(self.days) or len(set(self.times)) != len(self.times):
            raise ValueError("duplicate time or weekday")
        self.days.sort()
        self.times.sort()
        return self


Plan = Annotated[Manual | Interval | Fixed, Field(discriminator="mode")]
parse_plan = TypeAdapter(Plan).validate_python


class PreviewRequest(Model):
    schedule: Plan
    anchor: StrictInt | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def anchor_for_interval(self) -> Self:
        if self.anchor is not None and self.schedule.mode != "interval":
            raise ValueError("only interval schedules have a start time")
        return self


class PreviewTimes(Model):
    as_of: int
    timezone: Literal["Asia/Shanghai"] = "Asia/Shanghai"
    schedule: Plan
    next_runs: list[int] = Field(max_length=3)
