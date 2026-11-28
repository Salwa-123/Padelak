from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, status

from app.deps import CurrentUser, DbSession, require_roles
from app.models.user import Role, User
from app.payments.base import PaymentProvider
from app.payments.provider import get_provider
from app.schemas.coach import (
    AvailabilityIn,
    CoachAvailability,
    CoachCard,
    CoachDetail,
    CoachProfileIn,
    CoachProfileRead,
    CoachSessionCreate,
    CoachSessionForCoach,
    CoachSessionRead,
    ReviewIn,
    ReviewRead,
)
from app.services import coaches

# ---------- public: "Book a coach" ----------

public = APIRouter(prefix="/coaches", tags=["coaches"])


@public.get("", response_model=list[CoachCard])
def find_coaches(
    db: DbSession,
    club_id: int | None = None,
    min_rating: Annotated[float | None, Query(ge=1, le=5)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    """Coaches, best rated first. Filter by club or minimum rating."""
    return coaches.search(db, club_id, min_rating, limit, offset)


@public.get("/{coach_id}", response_model=CoachDetail)
def coach_page(coach_id: int, db: DbSession):
    return coaches.detail(db, coach_id)


@public.get("/{coach_id}/availability", response_model=CoachAvailability)
def coach_availability(
    coach_id: int,
    db: DbSession,
    start_date: date | None = None,
    days: Annotated[int, Query(ge=1, le=14)] = 7,
    duration_minutes: int = 60,
):
    """Free session start times per day, with the club for each."""
    return coaches.availability(db, coach_id, start_date, days, duration_minutes)


@public.get("/{coach_id}/reviews", response_model=list[ReviewRead])
def coach_reviews(
    coach_id: int,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    coaches.get_public(db, coach_id)
    return [coaches.review_read(r) for r in coaches.list_reviews(db, coach_id, limit, offset)]


@public.post("/{coach_id}/reviews", response_model=ReviewRead, status_code=status.HTTP_201_CREATED)
def rate_coach(coach_id: int, data: ReviewIn, user: CurrentUser, db: DbSession):
    """1-5 stars, after a finished paid session. Sending again updates your review."""
    return coaches.review_read(coaches.review(db, user, coach_id, data))


# ---------- players: sessions ----------

sessions = APIRouter(tags=["coach sessions"])


@sessions.post("/coach-sessions", response_model=CoachSessionRead, status_code=status.HTTP_201_CREATED)
def book_session(data: CoachSessionCreate, user: CurrentUser, db: DbSession):
    """"Book session": holds the time for 15 minutes. Pay with POST /checkout
    (`{"items":[{"kind":"coach_session","id":...}]}`) then POST /orders/{id}/pay."""
    s = coaches.book(db, user, data.coach_id, data.starts_at, data.duration_minutes)
    return coaches.session_read(s)


@sessions.get("/me/coach-sessions", response_model=list[CoachSessionRead])
def my_sessions(user: CurrentUser, db: DbSession, when: Literal["upcoming", "past"] = "upcoming"):
    return [coaches.session_read(s) for s in coaches.my_sessions(db, user, when == "upcoming")]


@sessions.post("/coach-sessions/{session_id}/cancel", response_model=CoachSessionRead)
def cancel_session(
    session_id: int,
    user: CurrentUser,
    db: DbSession,
    provider: Annotated[PaymentProvider, Depends(get_provider)],
):
    """Unpaid: always. Paid: full refund, up to 24 hours before the start."""
    return coaches.session_read(coaches.cancel(db, user, session_id, provider))


# ---------- coaches: their own profile ----------

Coach = Annotated[User, Depends(require_roles(Role.coach))]

me = APIRouter(prefix="/my/coach-profile", tags=["coach: my profile"])


@me.get("", response_model=CoachProfileRead)
def get_my_profile(user: Coach, db: DbSession):
    return coaches.profile_read(coaches.my_profile(db, user))


@me.put("", response_model=CoachProfileRead)
def save_my_profile(data: CoachProfileIn, user: Coach, db: DbSession):
    """Create or update: bio, price per hour (court included) and the clubs you teach at.
    Your name and photo come from your account profile (/me)."""
    return coaches.profile_read(coaches.upsert_profile(db, user, data))


@me.put("/availability", response_model=CoachProfileRead)
def save_my_hours(data: AvailabilityIn, user: Coach, db: DbSession):
    """Replace your weekly hours, e.g. `{"windows":[{"club_id":1,"weekday":1,"starts_at":"16:00","ends_at":"20:00"}]}`."""
    return coaches.profile_read(coaches.set_availability(db, user, data.windows))


@me.get("/sessions", response_model=list[CoachSessionForCoach])
def my_booked_sessions(user: Coach, db: DbSession, when: Literal["upcoming", "past"] = "upcoming"):
    return [coaches.session_for_coach(s) for s in coaches.sessions_for_coach(db, user, when == "upcoming")]
