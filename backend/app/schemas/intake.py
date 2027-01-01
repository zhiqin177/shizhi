"""Calendar dates are local to Shanghai and always include both endpoints."""

from datetime import date
from typing import Annotated, Literal, Self

from pydantic import Field, StrictBool, StrictInt, field_validator, model_validator

from app.schemas.contracts import Model

IntakeMode = Literal["last_7_days", "last_30_days", "all", "custom"]


class IntakeChoice(Model):
    mode: IntakeMode
    anchor_date: date | None = None
    start_date: date | None = None
    end_date: date | None = None

    @field_validator("anchor_date", "start_date", "end_date", mode="before")
    @classmethod
    def calendar_day(cls, value):
        if not isinstance(value, str) or len(value) != 10:
            raise ValueError("expected YYYY-MM-DD")
        parsed = date.fromisoformat(value)
        if parsed.isoformat() != value:
            raise ValueError("expected YYYY-MM-DD")
        return parsed

    @model_validator(mode="after")
    def endpoints(self) -> Self:
        if self.mode == "custom":
            if not self.start_date or not self.end_date or self.start_date > self.end_date:
                raise ValueError("expected a closed date range")
        elif self.start_date or self.end_date:
            raise ValueError("preset dates are calculated by the server")
        return self


Count = Annotated[StrictInt, Field(ge=0)]


class IntakeReceipt(Model):
    mode: IntakeMode
    start_date: date | None
    end_date: date
    timezone: Literal["Asia/Shanghai"] = "Asia/Shanghai"
    as_of: Annotated[StrictInt, Field(gt=0)]
    limited_by_grant: StrictBool = False
    resumed: StrictBool = False
    outside: Count = 0
    undated: Count = 0
    answers_withheld: Count = 0

    @model_validator(mode="after")
    def bounds(self) -> Self:
        if self.start_date is None and self.mode != "all":
            raise ValueError("missing lower bound")
        if self.start_date and self.start_date > self.end_date:
            raise ValueError("invalid range")
        return self
