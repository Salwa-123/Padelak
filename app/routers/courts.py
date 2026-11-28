from datetime import date
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from app.deps import CurrentUser, DbSession
from app.schemas.club import CourtDetail, CourtListItem
from app.schemas.reservation import Availability
from app.schemas.review import ReviewIn, ReviewRead
from app.services import courts, reservations, reviews

router = APIRouter(prefix="/courts", tags=["courts"])


@router.get("", response_model=list[CourtListItem])
def search_courts(
    db: DbSession,
    lat: Annotated[float | None, Query(ge=-90, le=90, description="Player's GPS latitude")] = None,
    lng: Annotated[float | None, Query(ge=-180, le=180, description="Player's GPS longitude")] = None,
    radius_km: Annotated[float, Query(gt=0, le=200)] = 20,
    city: Annotated[str | None, Query(max_length=100)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
):
    """"Courts near me": send lat & lng to get courts sorted by distance."""
    if (lat is None) != (lng is None):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Send both lat and lng, or neither"
        )
    return courts.search(db, lat, lng, radius_km, city, limit)


@router.get("/{court_id}", response_model=CourtDetail)
def get_court(court_id: int, db: DbSession):
    return courts.get_public_court(db, court_id)


@router.get("/{court_id}/reviews", response_model=list[ReviewRead])
def court_reviews(
    court_id: int,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    return [reviews.read(r) for r in courts.list_reviews(db, court_id, limit, offset)]


@router.post("/{court_id}/reviews", response_model=ReviewRead, status_code=status.HTTP_201_CREATED)
def rate_court(court_id: int, data: ReviewIn, user: CurrentUser, db: DbSession):
    """1-5 stars, after a paid booking on this court has finished. Sending again updates it."""
    return reviews.read(courts.review_court(db, user, court_id, data))


@router.get("/{court_id}/availability", response_model=Availability)
def court_availability(
    court_id: int,
    db: DbSession,
    start_date: Annotated[date | None, Query(description="Defaults to today (club time)")] = None,
    days: Annotated[int, Query(ge=1, le=14)] = 7,
    duration_minutes: int = 90,
):
    """Free start times per day ("This week: M T W T F S S, pick a slot")."""
    return reservations.availability(db, court_id, start_date, days, duration_minutes)
