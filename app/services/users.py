from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import hash_password, verify_password_or_dummy
from app.models.user import User
from app.schemas.user import UserCreate, UserUpdate


def get_by_email(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(User.email == email.lower()))


def register(db: Session, data: UserCreate) -> User:
    email = data.email.lower()
    if get_by_email(db, email):
        raise HTTPException(status.HTTP_409_CONFLICT, "Email is already registered")

    user = User(
        email=email,
        password_hash=hash_password(data.password),
        name=data.name,
        gender=data.gender,
        role=data.role,
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError:  # two sign-ups with the same email at the same moment
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Email is already registered")
    db.refresh(user)
    return user


def authenticate(db: Session, email: str, password: str) -> User | None:
    user = get_by_email(db, email)
    ok = verify_password_or_dummy(password, user.password_hash if user else None)
    if not ok or user is None or not user.is_active:
        return None
    return user


def refresh_matches_played(db: Session, user: User) -> User:
    """"Matches played" = paid court bookings that have finished + full partner games
    that have started. Recounted when the profile or home screen is opened."""
    from app.core import clock
    from app.models.partners import GameStatus, MatchPost, MatchPostPlayer
    from app.models.reservation import Reservation, ReservationStatus

    now = clock.now()
    courts = db.scalar(
        select(func.count()).select_from(Reservation).where(
            Reservation.user_id == user.id,
            Reservation.status == ReservationStatus.confirmed,
            Reservation.ends_at <= now,
        )
    )
    games = db.scalar(
        select(func.count())
        .select_from(MatchPost)
        .join(MatchPostPlayer)
        .where(
            MatchPostPlayer.user_id == user.id,
            MatchPost.status == GameStatus.full,
            MatchPost.starts_at <= now,
        )
    )
    total = courts + games
    if user.matches_played != total:
        user.matches_played = total
        db.commit()
        db.refresh(user)
    return user


def update_profile(db: Session, user: User, data: UserUpdate) -> User:
    for field, value in data.model_dump(exclude_unset=True).items():
        if value is None and field in ("name", "open_to_play"):
            continue  # these can't be cleared
        if field == "name":
            value = value.strip()
        setattr(user, field, value)
    db.commit()
    db.refresh(user)
    return user
