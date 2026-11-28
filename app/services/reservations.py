"""Court availability and reservations.

Rules
- Bookings start on the hour or half hour and last 60, 90 or 120 minutes.
- They must fit inside the club's opening hours (which may run past midnight).
- A new booking is `pending_payment` and holds the slot for a few minutes;
  paying at checkout makes it `confirmed`, otherwise it becomes `expired`.
- Double booking is blocked by the database (see ReservationSlot).
"""

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import clock
from app.core.config import settings
from app.models.club import Club, Court
from app.models.payment import OrderItemKind
from app.models.reservation import Reservation, ReservationSlot, ReservationStatus
from app.models.user import User
from app.payments.base import PaymentProvider
from app.schemas.reservation import (
    Availability,
    DayAvailability,
    OwnerReservationRead,
    ReservationRead,
    Slot,
)
from app.services import checkout
from app.services.courts import get_public_court

BLOCK = timedelta(minutes=30)
UTC = timezone.utc


def _bad(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail)


def club_tz(club: Club) -> ZoneInfo:
    return ZoneInfo(club.timezone)


def opening_window(club: Club, day: date) -> tuple[datetime, datetime]:
    """When the club opens and closes for the business day `day` (closing may be the next day)."""
    tz = club_tz(club)
    opens = datetime.combine(day, club.opens_at, tzinfo=tz)
    closes = datetime.combine(day, club.closes_at, tzinfo=tz)
    if closes <= opens:
        closes += timedelta(days=1)
    return opens, closes


def blocks_for(starts_at: datetime, minutes: int) -> list[datetime]:
    """The 30-minute blocks (in UTC) a booking occupies."""
    start = starts_at.astimezone(UTC)
    return [start + i * BLOCK for i in range(minutes // 30)]


def price_for(court: Court, minutes: int) -> int:
    return court.price_per_hour_piasters * minutes // 60


def check_duration(minutes: int) -> None:
    if minutes not in settings.reservation_durations:
        allowed = ", ".join(str(m) for m in settings.reservation_durations)
        raise _bad(f"Duration must be one of: {allowed} minutes")


def _taken_blocks(db: Session, court_id: int, start: datetime, end: datetime, now: datetime) -> set[datetime]:
    rows = db.scalars(
        select(ReservationSlot.starts_at)
        .join(ReservationSlot.reservation)
        .where(
            ReservationSlot.court_id == court_id,
            ReservationSlot.starts_at >= start,
            ReservationSlot.starts_at < end,
            Reservation.is_active_at(now),
        )
    )
    return set(rows)


def expire_stale_holds(db: Session, now: datetime) -> None:
    """Marks unpaid holds past their deadline as expired and frees their slots."""
    stale = db.scalars(
        select(Reservation).where(
            Reservation.status == ReservationStatus.pending_payment,
            Reservation.expires_at <= now,
        )
    ).all()
    for r in stale:
        r.status = ReservationStatus.expired
        r.slots.clear()
    db.flush()


# ---------- availability ----------


def availability(
    db: Session, court_id: int, start_date: date | None, days: int, duration: int
) -> Availability:
    check_duration(duration)
    court = get_public_court(db, court_id)
    club = court.club
    tz = club_tz(club)
    now = clock.now()
    latest_start = now + timedelta(days=settings.booking_window_days)
    first_day = start_date or now.astimezone(tz).date()
    length = timedelta(minutes=duration)

    windows = [(d, *opening_window(club, d)) for d in (first_day + timedelta(days=i) for i in range(days))]
    taken = _taken_blocks(db, court.id, windows[0][1], windows[-1][2], now)

    result = []
    for day, opens, closes in windows:
        slots = []
        t = opens
        while t + length <= closes:
            if now < t <= latest_start and not any(b in taken for b in blocks_for(t, duration)):
                slots.append(Slot(starts_at=t, ends_at=t + length))
            t += BLOCK
        result.append(DayAvailability(date=day, weekday=day.strftime("%A"), slots=slots))

    return Availability(
        court_id=court.id,
        timezone=club.timezone,
        duration_minutes=duration,
        price_piasters=price_for(court, duration),
        days=result,
    )


# ---------- booking ----------


def create_reservation(
    db: Session, user: User, court_id: int, starts_at: datetime, duration: int
) -> Reservation:
    check_duration(duration)
    court = get_public_court(db, court_id)
    club = court.club
    tz = club_tz(club)
    now = clock.now()

    if starts_at.tzinfo is None:
        starts_at = starts_at.replace(tzinfo=tz)
    local = starts_at.astimezone(tz)
    length = timedelta(minutes=duration)

    if local.minute not in (0, 30) or local.second or local.microsecond:
        raise _bad("Bookings start on the hour or half hour (e.g. 19:00 or 19:30)")
    if starts_at <= now:
        raise _bad("That time has already passed")
    if starts_at > now + timedelta(days=settings.booking_window_days):
        raise _bad(f"You can book up to {settings.booking_window_days} days ahead")

    fits = False
    for day in (local.date() - timedelta(days=1), local.date()):
        opens, closes = opening_window(club, day)
        if opens <= starts_at and starts_at + length <= closes:
            fits = True
    if not fits:
        raise _bad(
            f"The club is open {club.opens_at:%H:%M}-{club.closes_at:%H:%M}; "
            "the booking must fit inside opening hours"
        )

    expire_stale_holds(db, now)

    holds = db.scalar(
        select(func.count()).select_from(Reservation).where(
            Reservation.user_id == user.id,
            Reservation.status == ReservationStatus.pending_payment,
            Reservation.expires_at > now,
        )
    )
    if holds >= settings.max_pending_reservations:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "You have too many unpaid bookings. Pay or cancel one first.",
        )

    reservation = Reservation(
        court_id=court.id,
        user_id=user.id,
        starts_at=starts_at,
        ends_at=starts_at + length,
        status=ReservationStatus.pending_payment,
        price_piasters=price_for(court, duration),
        expires_at=now + timedelta(minutes=settings.reservation_hold_minutes),
    )
    reservation.slots = [
        ReservationSlot(court_id=court.id, starts_at=b) for b in blocks_for(starts_at, duration)
    ]
    db.add(reservation)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Sorry, that time is already booked")
    db.refresh(reservation)
    return reservation


def cancel_reservation(
    db: Session, user: User, reservation_id: int, provider: PaymentProvider
) -> Reservation:
    """Cancels the player's own booking. Paid bookings are refunded in full, but only
    up to REFUND_CUTOFF_HOURS before the start."""
    r = db.get(Reservation, reservation_id)
    if r is None or r.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Reservation not found")
    now = clock.now()
    if r.status not in (ReservationStatus.pending_payment, ReservationStatus.confirmed):
        raise HTTPException(status.HTTP_409_CONFLICT, f"Reservation is already {r.status.value}")
    if r.starts_at <= now:
        raise HTTPException(status.HTTP_409_CONFLICT, "This booking has already started")
    if r.status == ReservationStatus.confirmed:
        if r.starts_at - now < timedelta(hours=settings.refund_cutoff_hours):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"Paid bookings can be cancelled up to {settings.refund_cutoff_hours} hours before they start",
            )
        checkout.refund_item(
            db, provider, OrderItemKind.court_reservation, r.id, "Cancelled by player"
        )
    r.status = ReservationStatus.cancelled
    r.cancelled_at = now
    r.slots.clear()
    db.commit()
    db.refresh(r)
    return r


def my_reservations(db: Session, user: User, upcoming: bool) -> list[Reservation]:
    now = clock.now()
    expire_stale_holds(db, now)
    db.commit()
    q = select(Reservation).where(Reservation.user_id == user.id)
    if upcoming:
        q = q.where(Reservation.ends_at > now, Reservation.is_active_at(now)).order_by(
            Reservation.starts_at
        )
    else:
        q = q.where(~(Reservation.ends_at > now) | ~Reservation.is_active_at(now)).order_by(
            Reservation.starts_at.desc()
        )
    return list(db.scalars(q))


def club_reservations(db: Session, club: Club, day: date) -> list[Reservation]:
    """Active bookings for a club's business day (owner view)."""
    opens, closes = opening_window(club, day)
    now = clock.now()
    return list(
        db.scalars(
            select(Reservation)
            .join(Reservation.court)
            .where(
                Court.club_id == club.id,
                Reservation.starts_at >= opens,
                Reservation.starts_at < closes,
                Reservation.is_active_at(now),
            )
            .order_by(Reservation.starts_at, Court.name)
        )
    )


# ---------- response shapes ----------


def to_read(r: Reservation) -> ReservationRead:
    club = r.court.club
    tz = club_tz(club)
    return ReservationRead(
        id=r.id,
        court_id=r.court_id,
        court_name=r.court.name,
        club_id=club.id,
        club_name=club.name,
        starts_at=r.starts_at.astimezone(tz),
        ends_at=r.ends_at.astimezone(tz),
        duration_minutes=int((r.ends_at - r.starts_at).total_seconds() // 60),
        status=r.status,
        price_piasters=r.price_piasters,
        expires_at=(
            r.expires_at.astimezone(tz)
            if r.expires_at and r.status == ReservationStatus.pending_payment
            else None
        ),
    )


def to_owner_read(r: Reservation) -> OwnerReservationRead:
    return OwnerReservationRead(
        **to_read(r).model_dump(), player_id=r.user_id, player_name=r.user.name
    )
