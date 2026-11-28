from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.deps import DbSession, require_roles
from app.models.user import Role, User
from app.schemas.club import (
    ClubCreate,
    ClubUpdate,
    ClubWithCourts,
    CourtCreate,
    CourtRead,
    CourtUpdate,
)
from app.schemas.reservation import OwnerReservationRead
from app.services import clubs, reservations

# Court owners manage their own clubs; admins can manage all of them.
Owner = Annotated[User, Depends(require_roles(Role.court_owner, Role.admin))]

router = APIRouter(prefix="/my", tags=["owner: clubs & courts"])


@router.post("/clubs", response_model=ClubWithCourts, status_code=status.HTTP_201_CREATED)
def create_club(data: ClubCreate, user: Owner, db: DbSession):
    return clubs.create_club(db, user, data)


@router.get("/clubs", response_model=list[ClubWithCourts])
def list_my_clubs(user: Owner, db: DbSession):
    return clubs.list_managed_clubs(db, user)


@router.get("/clubs/{club_id}", response_model=ClubWithCourts)
def get_my_club(club_id: int, user: Owner, db: DbSession):
    return clubs.get_managed_club(db, user, club_id)


@router.patch("/clubs/{club_id}", response_model=ClubWithCourts)
def update_my_club(club_id: int, data: ClubUpdate, user: Owner, db: DbSession):
    return clubs.update_club(db, clubs.get_managed_club(db, user, club_id), data)


@router.post(
    "/clubs/{club_id}/courts", response_model=CourtRead, status_code=status.HTTP_201_CREATED
)
def add_court(club_id: int, data: CourtCreate, user: Owner, db: DbSession):
    return clubs.add_court(db, clubs.get_managed_club(db, user, club_id), data)


@router.patch("/courts/{court_id}", response_model=CourtRead)
def update_court(court_id: int, data: CourtUpdate, user: Owner, db: DbSession):
    return clubs.update_court(db, clubs.get_managed_court(db, user, court_id), data)


@router.get("/clubs/{club_id}/reservations", response_model=list[OwnerReservationRead])
def club_reservations(
    club_id: int,
    user: Owner,
    db: DbSession,
    day: Annotated[date, Query(alias="date", description="Business day, e.g. 2026-12-05")],
):
    club = clubs.get_managed_club(db, user, club_id)
    return [reservations.to_owner_read(r) for r in reservations.club_reservations(db, club, day)]
