from datetime import date, datetime, time

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.reservation import ReservationStatus
from app.schemas.review import ReviewIn, ReviewRead  # noqa: F401  (re-exported)

WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


class ClubRef(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    city: str


# ---------- coach managing their profile ----------


class CoachProfileIn(BaseModel):
    bio: str | None = Field(default=None, max_length=1000)
    years_experience: int | None = Field(default=None, ge=0, le=60)
    price_per_hour_piasters: int = Field(gt=0, le=10_000_000, description="Includes the court. 100 piasters = 1 EGP")
    club_ids: list[int] = Field(min_length=1, max_length=10, description="Clubs you teach at")
    is_active: bool = True

    @field_validator("club_ids")
    @classmethod
    def unique(cls, v: list[int]) -> list[int]:
        return list(dict.fromkeys(v))


class AvailabilityWindowIn(BaseModel):
    club_id: int
    weekday: int = Field(ge=0, le=6, description="0 = Monday ... 6 = Sunday")
    starts_at: time = Field(examples=["16:00"])
    ends_at: time = Field(examples=["20:00"])

    @model_validator(mode="after")
    def check_times(self):
        for t in (self.starts_at, self.ends_at):
            if t.minute not in (0, 30) or t.second or t.microsecond:
                raise ValueError("Times must be on the hour or half hour")
        if self.ends_at <= self.starts_at:
            raise ValueError("ends_at must be after starts_at (same day)")
        return self


class AvailabilityIn(BaseModel):
    windows: list[AvailabilityWindowIn] = Field(max_length=50)


class AvailabilityWindowRead(BaseModel):
    club: ClubRef
    weekday: int
    weekday_name: str
    starts_at: time
    ends_at: time


class CoachProfileRead(BaseModel):
    id: int
    name: str
    photo_url: str | None
    bio: str | None
    years_experience: int | None
    price_per_hour_piasters: int
    is_active: bool
    rating_avg: float | None
    rating_count: int
    clubs: list[ClubRef]
    availability: list[AvailabilityWindowRead]


# ---------- players browsing ----------


class CoachCard(BaseModel):
    """One card on the "Book a coach" screen."""

    id: int
    name: str
    photo_url: str | None
    clubs: list[ClubRef]
    rating_avg: float | None = Field(description="e.g. 4.8 (out of 5); null until first review")
    rating_count: int
    price_per_hour_piasters: int
    years_experience: int | None


class CoachDetail(CoachCard):
    bio: str | None
    availability: list[AvailabilityWindowRead]
    recent_reviews: list[ReviewRead]


class CoachSlot(BaseModel):
    starts_at: datetime
    ends_at: datetime
    club: ClubRef


class CoachDay(BaseModel):
    date: date
    weekday: str
    slots: list[CoachSlot]


class CoachAvailability(BaseModel):
    coach_id: int
    duration_minutes: int
    price_piasters: int
    days: list[CoachDay]


# ---------- sessions ----------


class CoachSessionCreate(BaseModel):
    coach_id: int
    starts_at: datetime = Field(description="Without a UTC offset it is read as Cairo time")
    duration_minutes: int = 60


class CoachSessionRead(BaseModel):
    id: int
    coach_id: int
    coach_name: str
    club: ClubRef
    starts_at: datetime
    ends_at: datetime
    duration_minutes: int
    status: ReservationStatus
    price_piasters: int
    expires_at: datetime | None


class CoachSessionForCoach(CoachSessionRead):
    player_id: int
    player_name: str
