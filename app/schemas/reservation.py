from datetime import date, datetime

from pydantic import BaseModel, Field

from app.models.reservation import ReservationStatus


class ReservationCreate(BaseModel):
    court_id: int
    starts_at: datetime = Field(
        description="e.g. 2026-12-05T19:00:00+02:00. Without a UTC offset it is read as the club's local time.",
    )
    duration_minutes: int = 90


class ReservationRead(BaseModel):
    id: int
    court_id: int
    court_name: str
    club_id: int
    club_name: str
    starts_at: datetime  # in the club's local time
    ends_at: datetime
    duration_minutes: int
    status: ReservationStatus
    price_piasters: int
    expires_at: datetime | None = Field(
        description="Pay before this time or the slot is released (only while pending_payment)."
    )


class OwnerReservationRead(ReservationRead):
    player_id: int
    player_name: str


class Slot(BaseModel):
    starts_at: datetime
    ends_at: datetime


class DayAvailability(BaseModel):
    date: date
    weekday: str
    slots: list[Slot]


class Availability(BaseModel):
    court_id: int
    timezone: str
    duration_minutes: int
    price_piasters: int
    days: list[DayAvailability]
