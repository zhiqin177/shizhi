"""A preference can never carry the switch that authorizes a scan."""

from pydantic import Field, field_validator

from app.schemas.library import Decision, ScanLocation, ScanPermission


class DiscoveryLocations(Decision):
    locations: list[ScanLocation] = Field(min_length=1, max_length=3)

    @field_validator("locations")
    @classmethod
    def distinct(cls, values):
        return ScanPermission.no_duplicate_locations(values)
