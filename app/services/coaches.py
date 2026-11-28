"""Book a coach: coach profiles, weekly availability, sessions and reviews.

Sessions follow the same rules as court reservations (see reservations.py): 30-minute
steps, 60/90/120 minutes, a 15-minute unpaid hold, payment through checkout, refunds up
to 24 hours before. The coach's price includes the court.
"""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import clock
from app.core.config import settings
from app.models.club import Club
from app.models.coach import CoachAvailability, CoachProfile, CoachSession, CoachSessionSlot
from app.models.payment import OrderItemKind
from app.models.reservation import ReservationStatus
from app.models.review import Review, ReviewTarget
from app.models.user import User
from app.payments.base import PaymentProvider
from app.schemas.coach import (
    WEEKDAYS,
    AvailabilityWindowIn,
    AvailabilityWindowRead,
    ClubRef,
    CoachAvailability as CoachAvailabilityOut,
    CoachCard,
    CoachDay,
    CoachDetail,
    CoachProfileIn,
    CoachProfileRead,
    CoachSessionForCoach,
    CoachSessionRead,
    CoachSlot,
    ReviewIn,
    ReviewRead,
)
from app.services import checkout, reviews
from app.services.reservations import BLOCK, blocks_for, check_duration


def _bad(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail)


# ---------- shapes ----------


def _window_read(w: CoachAvailability) -> AvailabilityWindowRead:
    return AvailabilityWindowRead(
        club=ClubRef.model_validate(w.club),
        weekday=w.weekday,
        weekday_name=WEEKDAYS[w.weekday],
        starts_at=w.starts_at,
        ends_at=w.ends_at,
    )


def _card(c: CoachProfile) -> CoachCard:
    return CoachCard(
        id=c.id,
        name=c.user.name,
        photo_url=c.user.photo_url,
        clubs=[ClubRef.model_validate(club) for club in c.clubs],
        rating_avg=round(c.rating_avg, 1) if c.rating_avg is not None else None,
        rating_count=c.rating_count,
        price_per_hour_piasters=c.price_per_hour_piasters,
        years_experience=c.years_experience,
    )


def search_card(c: CoachProfile) -> CoachCard:
    return _card(c)


def profile_read(c: CoachProfile) -> CoachProfileRead:
    return CoachProfileRead(
        **_card(c).model_dump(),
        bio=c.bio,
        is_active=c.is_active,
        availability=[_window_read(w) for w in c.availability],
    )


def session_read(s: CoachSession) -> CoachSessionRead:
    tz = ZoneInfo(s.club.timezone)
    return CoachSessionRead(
        id=s.id,
        coach_id=s.coach_id,
        coach_name=s.coach.user.name,
        club=ClubRef.model_validate(s.club),
        starts_at=s.starts_at.astimezone(tz),
        ends_at=s.ends_at.astimezone(tz),
        duration_minutes=int((s.ends_at - s.starts_at).total_seconds() // 60),
        status=s.status,
        price_piasters=s.price_piasters,
        expires_at=(
            s.expires_at.astimezone(tz)
            if s.expires_at and s.status == ReservationStatus.pending_payment
            else None
        ),
    )


def session_for_coach(s: CoachSession) -> CoachSessionForCoach:
    return CoachSessionForCoach(**session_read(s).model_dump(), player_id=s.user_id, player_name=s.user.name)


# ---------- coach: own profile ----------


def my_profile(db: Session, user: User) -> CoachProfile:
    c = db.scalar(select(CoachProfile).where(CoachProfile.user_id == user.id))
    if c is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Create your coach profile first (PUT /my/coach-profile)")
    return c


def upsert_profile(db: Session, user: User, data: CoachProfileIn) -> CoachProfile:
    clubs = list(db.scalars(select(Club).where(Club.id.in_(data.club_ids), Club.is_active)))
    if len(clubs) != len(data.club_ids):
        raise _bad("One of the clubs doesn't exist")

    c = db.scalar(select(CoachProfile).where(CoachProfile.user_id == user.id))
    if c is None:
        c = CoachProfile(user_id=user.id)
        db.add(c)
    c.bio = data.bio
    c.years_experience = data.years_experience
    c.price_per_hour_piasters = data.price_per_hour_piasters
    c.is_active = data.is_active
    c.clubs = clubs
    # Drop availability at clubs the coach no longer teaches at.
    keep = {club.id for club in clubs}
    c.availability = [w for w in c.availability if w.club_id in keep]
    db.commit()
    db.refresh(c)
    return c


def set_availability(db: Session, user: User, windows: list[AvailabilityWindowIn]) -> CoachProfile:
    c = my_profile(db, user)
    my_clubs = {club.id for club in c.clubs}
    for w in windows:
        if w.club_id not in my_clubs:
            raise _bad(f"Add club {w.club_id} to your profile before adding hours there")

    by_day = sorted(windows, key=lambda w: (w.weekday, w.starts_at))
    for a, b in zip(by_day, by_day[1:]):
        if a.weekday == b.weekday and b.starts_at < a.ends_at:
            raise _bad(f"Your {WEEKDAYS[a.weekday]} hours overlap")

    c.availability = [
        CoachAvailability(club_id=w.club_id, weekday=w.weekday, starts_at=w.starts_at, ends_at=w.ends_at)
        for w in by_day
    ]
    db.commit()
    db.refresh(c)
    return c


def sessions_for_coach(db: Session, user: User, upcoming: bool) -> list[CoachSession]:
    c = my_profile(db, user)
    now = clock.now()
    q = select(CoachSession).where(CoachSession.coach_id == c.id, CoachSession.is_active_at(now))
    if upcoming:
        q = q.where(CoachSession.ends_at > now).order_by(CoachSession.starts_at)
    else:
        q = q.where(CoachSession.ends_at <= now).order_by(CoachSession.starts_at.desc())
    return list(db.scalars(q))


# ---------- players: finding a coach ----------


def search(db: Session, club_id: int | None, min_rating: float | None, limit: int, offset: int) -> list[CoachCard]:
    q = select(CoachProfile).join(CoachProfile.user).where(CoachProfile.is_active, User.is_active)
    if club_id is not None:
        q = q.where(CoachProfile.clubs.any(Club.id == club_id))
    if min_rating is not None:
        q = q.where(CoachProfile.rating_avg >= min_rating)
    q = q.order_by(
        CoachProfile.rating_avg.is_(None),  # unrated coaches last
        CoachProfile.rating_avg.desc(),
        CoachProfile.rating_count.desc(),
        CoachProfile.id,
    )
    return [_card(c) for c in db.scalars(q.limit(limit).offset(offset))]


def get_public(db: Session, coach_id: int) -> CoachProfile:
    c = db.get(CoachProfile, coach_id)
    if c is None or not c.is_active or not c.user.is_active:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Coach not found")
    return c


def detail(db: Session, coach_id: int) -> CoachDetail:
    c = get_public(db, coach_id)
    return CoachDetail(
        **_card(c).model_dump(),
        bio=c.bio,
        availability=[_window_read(w) for w in c.availability],
        recent_reviews=[reviews.read(r) for r in list_reviews(db, coach_id, 5)],
    )


def _home_tz(c: CoachProfile) -> ZoneInfo:
    if c.availability:
        return ZoneInfo(c.availability[0].club.timezone)
    return ZoneInfo(settings.default_timezone)


def _window_bounds(w: CoachAvailability, day: date) -> tuple[datetime, datetime]:
    tz = ZoneInfo(w.club.timezone)
    return datetime.combine(day, w.starts_at, tzinfo=tz), datetime.combine(day, w.ends_at, tzinfo=tz)


def availability(db: Session, coach_id: int, start_date: date | None, days: int, duration: int) -> CoachAvailabilityOut:
    check_duration(duration)
    c = get_public(db, coach_id)
    now = clock.now()
    latest = now + timedelta(days=settings.booking_window_days)
    length = timedelta(minutes=duration)
    first_day = start_date or now.astimezone(_home_tz(c)).date()
    dates = [first_day + timedelta(days=i) for i in range(days)]

    range_start = datetime.combine(dates[0], datetime.min.time(), tzinfo=_home_tz(c)) - timedelta(days=1)
    range_end = range_start + timedelta(days=days + 2)
    taken = set(
        db.scalars(
            select(CoachSessionSlot.starts_at)
            .join(CoachSessionSlot.session)
            .where(
                CoachSessionSlot.coach_id == c.id,
                CoachSessionSlot.starts_at >= range_start,
                CoachSessionSlot.starts_at < range_end,
                CoachSession.is_active_at(now),
            )
        )
    )

    result = []
    for day in dates:
        slots = []
        for w in c.availability:
            if w.weekday != day.weekday():
                continue
            opens, closes = _window_bounds(w, day)
            t = opens
            while t + length <= closes:
                if now < t <= latest and not any(b in taken for b in blocks_for(t, duration)):
                    slots.append(CoachSlot(starts_at=t, ends_at=t + length, club=ClubRef.model_validate(w.club)))
                t += BLOCK
        slots.sort(key=lambda s: s.starts_at)
        result.append(CoachDay(date=day, weekday=day.strftime("%A"), slots=slots))

    return CoachAvailabilityOut(
        coach_id=c.id,
        duration_minutes=duration,
        price_piasters=c.price_per_hour_piasters * duration // 60,
        days=result,
    )


# ---------- players: booking ----------


def expire_stale_holds(db: Session, now: datetime) -> None:
    stale = db.scalars(
        select(CoachSession).where(
            CoachSession.status == ReservationStatus.pending_payment,
            CoachSession.expires_at <= now,
        )
    ).all()
    for s in stale:
        s.status = ReservationStatus.expired
        s.slots.clear()
    db.flush()


def book(db: Session, user: User, coach_id: int, starts_at: datetime, duration: int) -> CoachSession:
    check_duration(duration)
    c = get_public(db, coach_id)
    if c.user_id == user.id:
        raise _bad("You can't book a session with yourself")
    now = clock.now()
    if starts_at.tzinfo is None:
        starts_at = starts_at.replace(tzinfo=_home_tz(c))
    length = timedelta(minutes=duration)

    if starts_at <= now:
        raise _bad("That time has already passed")
    if starts_at > now + timedelta(days=settings.booking_window_days):
        raise _bad(f"You can book up to {settings.booking_window_days} days ahead")

    window = None
    for w in c.availability:
        local = starts_at.astimezone(ZoneInfo(w.club.timezone))
        if local.weekday() != w.weekday:
            continue
        opens, closes = _window_bounds(w, local.date())
        if opens <= starts_at and starts_at + length <= closes:
            window = w
            break
    if window is None:
        raise _bad("The coach isn't available at that time")
    local = starts_at.astimezone(ZoneInfo(window.club.timezone))
    if local.minute not in (0, 30) or local.second or local.microsecond:
        raise _bad("Sessions start on the hour or half hour")

    expire_stale_holds(db, now)
    holds = db.scalar(
        select(func.count()).select_from(CoachSession).where(
            CoachSession.user_id == user.id,
            CoachSession.status == ReservationStatus.pending_payment,
            CoachSession.expires_at > now,
        )
    )
    if holds >= settings.max_pending_reservations:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "You have too many unpaid sessions. Pay or cancel one first."
        )

    session = CoachSession(
        coach_id=c.id,
        user_id=user.id,
        club_id=window.club_id,
        starts_at=starts_at,
        ends_at=starts_at + length,
        status=ReservationStatus.pending_payment,
        price_piasters=c.price_per_hour_piasters * duration // 60,
        expires_at=now + timedelta(minutes=settings.reservation_hold_minutes),
    )
    session.slots = [CoachSessionSlot(coach_id=c.id, starts_at=b) for b in blocks_for(starts_at, duration)]
    db.add(session)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Sorry, the coach is already booked then")
    db.refresh(session)
    return session


def cancel(db: Session, user: User, session_id: int, provider: PaymentProvider) -> CoachSession:
    s = db.get(CoachSession, session_id)
    if s is None or s.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Session not found")
    now = clock.now()
    if s.status not in (ReservationStatus.pending_payment, ReservationStatus.confirmed):
        raise HTTPException(status.HTTP_409_CONFLICT, f"Session is already {s.status.value}")
    if s.starts_at <= now:
        raise HTTPException(status.HTTP_409_CONFLICT, "This session has already started")
    if s.status == ReservationStatus.confirmed:
        if s.starts_at - now < timedelta(hours=settings.refund_cutoff_hours):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"Paid sessions can be cancelled up to {settings.refund_cutoff_hours} hours before they start",
            )
        checkout.refund_item(db, provider, OrderItemKind.coach_session, s.id, "Cancelled by player")
    s.status = ReservationStatus.cancelled
    s.cancelled_at = now
    s.slots.clear()
    db.commit()
    db.refresh(s)
    return s


def my_sessions(db: Session, user: User, upcoming: bool) -> list[CoachSession]:
    now = clock.now()
    expire_stale_holds(db, now)
    db.commit()
    q = select(CoachSession).where(CoachSession.user_id == user.id)
    if upcoming:
        q = q.where(CoachSession.ends_at > now, CoachSession.is_active_at(now)).order_by(CoachSession.starts_at)
    else:
        q = q.where(~(CoachSession.ends_at > now) | ~CoachSession.is_active_at(now)).order_by(
            CoachSession.starts_at.desc()
        )
    return list(db.scalars(q))


# ---------- reviews ----------


def list_reviews(db: Session, coach_id: int, limit: int = 20, offset: int = 0) -> list[Review]:
    return reviews.list_for(db, ReviewTarget.coach, coach_id, limit, offset)


def review(db: Session, user: User, coach_id: int, data: ReviewIn) -> Review:
    """Players can rate a coach after a paid session with them has finished.
    Rating again replaces their earlier review."""
    c = get_public(db, coach_id)
    had_session = db.scalar(
        select(CoachSession.id)
        .where(
            CoachSession.user_id == user.id,
            CoachSession.coach_id == c.id,
            CoachSession.status == ReservationStatus.confirmed,
            CoachSession.ends_at <= clock.now(),
        )
        .limit(1)
    )
    if had_session is None:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "You can rate a coach after you've had a session with them"
        )

    r, c.rating_avg, c.rating_count = reviews.upsert(db, user, ReviewTarget.coach, c.id, data)
    db.commit()
    db.refresh(r)
    return r


def review_read(r: Review) -> ReviewRead:
    return reviews.read(r)
