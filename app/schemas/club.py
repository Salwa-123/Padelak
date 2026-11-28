from datetime import time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.config import settings


def _half_hour(t: time | None) -> time | None:
    if t is not None and (t.minute not in (0, 30) or t.second or t.microsecond):
        raise ValueError("Opening hours must be on the hour or half hour (e.g. 08:00, 23:30)")
    return t


def _valid_timezone(v: str | None) -> str | None:
    if v is None:
        return v
    try:
        ZoneInfo(v)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError("Unknown timezone (use e.g. Africa/Cairo)")
    return v


class ClubCreate(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    description: str | None = Field(default=None, max_length=1000)
    address: str | None = Field(default=None, max_length=255)
    city: str = Field(min_length=2, max_length=100)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    phone: str | None = Field(default=None, max_length=30)
    timezone: str = settings.default_timezone
    opens_at: time = Field(examples=["08:00"])
    closes_at: time = Field(examples=["02:00"], description="Earlier than opens_at = closes after midnight")

    _check_times = field_validator("opens_at", "closes_at")(_half_hour)
    _check_tz = field_validator("timezone")(_valid_timezone)


class ClubUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=100)
    description: str | None = Field(default=None, max_length=1000)
    address: str | None = Field(default=None, max_length=255)
    city: str | None = Field(default=None, min_length=2, max_length=100)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    phone: str | None = Field(default=None, max_length=30)
    timezone: str | None = None
    opens_at: time | None = None
    closes_at: time | None = None
    is_active: bool | None = None

    _check_times = field_validator("opens_at", "closes_at")(_half_hour)
    _check_tz = field_validator("timezone")(_valid_timezone)


class CourtCreate(BaseModel):
    name: str = Field(min_length=1, max_length=50, examples=["Court A"])
    is_indoor: bool = False
    price_per_hour_piasters: int = Field(
        gt=0, le=10_000_000, description="100 piasters = 1 EGP. 600 EGP/hour = 60000"
    )


class CourtUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=50)
    is_indoor: bool | None = None
    price_per_hour_piasters: int | None = Field(default=None, gt=0, le=10_000_000)
    is_active: bool | None = None


class CourtRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    club_id: int
    name: str
    is_indoor: bool
    price_per_hour_piasters: int
    is_active: bool
    rating_avg: float | None
    rating_count: int


class ClubRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: str | None
    address: str | None
    city: str
    latitude: float
    longitude: float
    phone: str | None
    timezone: str
    opens_at: time
    closes_at: time
    is_active: bool


class ClubWithCourts(ClubRead):
    courts: list[CourtRead]


class ClubBrief(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    city: str
    address: str | None
    latitude: float
    longitude: float
    opens_at: time
    closes_at: time


class CourtListItem(BaseModel):
    """One row of "Courts near me"."""

    id: int
    name: str
    is_indoor: bool
    price_per_hour_piasters: int
    club: ClubBrief
    distance_km: float | None
    matches_today: int
    rating_avg: float | None = Field(description="e.g. 4.6 (out of 5); null until first review")
    rating_count: int


class CourtDetail(CourtRead):
    club: ClubRead
