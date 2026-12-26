"""Shared time label for desktop cards and authorized phone feed slots."""

from typing import Literal

from app.schemas.contracts import Model


class ReadingTime(Model):
    basis: Literal["original", "daily", "record", "confirmed", "unknown"] = "unknown"
    precision: Literal["day", "minute", "unknown"] = "unknown"
    datetime: str | None = None
    label: str = "时间未注明"
