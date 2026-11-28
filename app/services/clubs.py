"""Court owners managing their clubs and courts."""

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.models.club import Club, Court
from app.models.user import Role, User
from app.schemas.club import ClubCreate, ClubUpdate, CourtCreate, CourtUpdate

# Fields that may be cleared by sending null. Others ignore null.
_CLUB_NULLABLE = {"description", "address", "phone"}


def _can_manage(user: User, club: Club) -> bool:
    return user.role == Role.admin or club.owner_id == user.id


def create_club(db: Session, owner: User, data: ClubCreate) -> Club:
    club = Club(owner_id=owner.id, **data.model_dump())
    db.add(club)
    db.commit()
    db.refresh(club)
    return club


def list_managed_clubs(db: Session, user: User) -> list[Club]:
    q = select(Club).options(selectinload(Club.courts)).order_by(Club.name)
    if user.role != Role.admin:
        q = q.where(Club.owner_id == user.id)
    return list(db.scalars(q))


def get_managed_club(db: Session, user: User, club_id: int) -> Club:
    club = db.get(Club, club_id)
    # 404 (not 403) so owners can't probe other owners' club ids.
    if club is None or not _can_manage(user, club):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Club not found")
    return club


def update_club(db: Session, club: Club, data: ClubUpdate) -> Club:
    for field, value in data.model_dump(exclude_unset=True).items():
        if value is None and field not in _CLUB_NULLABLE:
            continue
        setattr(club, field, value)
    db.commit()
    db.refresh(club)
    return club


def _commit_court(db: Session, court: Court) -> Court:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, "This club already has a court with that name"
        )
    db.refresh(court)
    return court


def add_court(db: Session, club: Club, data: CourtCreate) -> Court:
    court = Court(club_id=club.id, **data.model_dump())
    db.add(court)
    return _commit_court(db, court)


def get_managed_court(db: Session, user: User, court_id: int) -> Court:
    court = db.get(Court, court_id)
    if court is None or not _can_manage(user, court.club):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Court not found")
    return court


def update_court(db: Session, court: Court, data: CourtUpdate) -> Court:
    for field, value in data.model_dump(exclude_unset=True).items():
        if value is not None:
            setattr(court, field, value)
    return _commit_court(db, court)
