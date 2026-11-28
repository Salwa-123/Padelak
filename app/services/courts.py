"""Players finding courts ("Courts near me")."""

from collections import defaultdict
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, contains_eager

from app.core import clock
from app.models.club import Club, Court
from app.models.reservation import Reservation, ReservationStatus
from app.models.review import Review, ReviewTarget
from app.models.user import User
from app.schemas.club import ClubBrief, CourtListItem
from app.schemas.review import ReviewIn
from app.services import geo, reviews


def get_public_court(db: Session, court_id: int) -> Court:
    court = db.get(Court, court_id)
    if court is None or not court.is_active or not court.club.is_active:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Court not found")
    return court


def matches_today(db: Session, courts: list[Court], now: datetime) -> dict[int, int]:
    """How many active bookings start today (in each club's local time), per court."""
    if not courts:
        return {}
    rows = db.execute(
        select(Reservation.court_id, Reservation.starts_at).where(
            Reservation.court_id.in_([c.id for c in courts]),
            Reservation.starts_at >= now - timedelta(days=1),
            Reservation.starts_at < now + timedelta(days=2),
            Reservation.is_active_at(now),
        )
    ).all()
    tz_of = {c.id: ZoneInfo(c.club.timezone) for c in courts}
    counts: dict[int, int] = defaultdict(int)
    for court_id, starts_at in rows:
        tz = tz_of[court_id]
        if starts_at.astimezone(tz).date() == now.astimezone(tz).date():
            counts[court_id] += 1
    return counts


def search(
    db: Session,
    lat: float | None,
    lng: float | None,
    radius_km: float,
    city: str | None,
    limit: int,
) -> list[CourtListItem]:
    q = (
        select(Court)
        .join(Court.club)
        .options(contains_eager(Court.club))
        .where(Court.is_active, Club.is_active)
    )
    if city:
        q = q.where(func.lower(Club.city) == city.strip().lower())

    near = lat is not None and lng is not None
    if near:
        min_lat, max_lat, min_lng, max_lng = geo.bounding_box(lat, lng, radius_km)
        q = q.where(Club.latitude.between(min_lat, max_lat), Club.longitude.between(min_lng, max_lng))

    courts = list(db.scalars(q).unique())

    with_distance: list[tuple[Court, float | None]] = []
    for c in courts:
        d = geo.distance_km(lat, lng, c.club.latitude, c.club.longitude) if near else None
        if d is None or d <= radius_km:
            with_distance.append((c, d))

    with_distance.sort(key=lambda cd: (cd[1] if cd[1] is not None else 0, cd[0].club.name, cd[0].name))
    return list_items(db, with_distance[:limit])


def list_items(db: Session, courts: list[tuple[Court, float | None]]) -> list[CourtListItem]:
    """Builds "Court A - 2 km, 6 matches today" rows from (court, distance) pairs."""
    counts = matches_today(db, [c for c, _ in courts], clock.now())
    return [
        CourtListItem(
            id=c.id,
            name=c.name,
            is_indoor=c.is_indoor,
            price_per_hour_piasters=c.price_per_hour_piasters,
            club=ClubBrief.model_validate(c.club),
            distance_km=round(d, 1) if d is not None else None,
            matches_today=counts.get(c.id, 0),
            rating_avg=round(c.rating_avg, 1) if c.rating_avg is not None else None,
            rating_count=c.rating_count,
        )
        for c, d in courts
    ]


# ---------- reviews ----------


def review_court(db: Session, user: User, court_id: int, data: ReviewIn) -> Review:
    """Players can rate a court after a paid booking on it has finished."""
    court = get_public_court(db, court_id)
    played = db.scalar(
        select(Reservation.id)
        .where(
            Reservation.user_id == user.id,
            Reservation.court_id == court.id,
            Reservation.status == ReservationStatus.confirmed,
            Reservation.ends_at <= clock.now(),
        )
        .limit(1)
    )
    if played is None:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "You can rate a court after you've played a paid booking on it"
        )
    r, court.rating_avg, court.rating_count = reviews.upsert(db, user, ReviewTarget.court, court.id, data)
    db.commit()
    db.refresh(r)
    return r


def list_reviews(db: Session, court_id: int, limit: int, offset: int) -> list[Review]:
    get_public_court(db, court_id)
    return reviews.list_for(db, ReviewTarget.court, court_id, limit, offset)
