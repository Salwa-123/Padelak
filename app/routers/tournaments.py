from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel

from app.core import clock
from app.deps import CurrentUser, DbSession, require_roles
from app.models.user import Role
from app.payments.base import PaymentProvider
from app.payments.provider import get_provider
from app.schemas.tournament import (
    AdminTeam,
    LatestWinners,
    MyTeam,
    ResultsIn,
    TeamRegister,
    TournamentCard,
    TournamentCreate,
    TournamentDetail,
    TournamentUpdate,
)
from app.services import tournaments

Provider = Annotated[PaymentProvider, Depends(get_provider)]

router = APIRouter(tags=["tournaments"])


@router.get("/tournaments", response_model=list[TournamentCard])
def list_tournaments(
    db: DbSession,
    which: Literal["upcoming", "finished"] = "upcoming",
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
):
    return tournaments.list_tournaments(db, which, limit)


@router.get("/tournaments/latest-winners", response_model=LatestWinners | None)
def latest_winners(db: DbSession):
    """"Last winners" podium: the most recent finished tournament (null if none yet)."""
    return tournaments.latest_winners(db)


@router.get("/tournaments/{tournament_id}", response_model=TournamentDetail)
def tournament_page(tournament_id: int, db: DbSession):
    return tournaments.detail(tournaments.get(db, tournament_id), clock.now())


@router.post("/tournaments/{tournament_id}/teams", response_model=MyTeam, status_code=status.HTTP_201_CREATED)
def join_with_partner(tournament_id: int, data: TeamRegister, user: CurrentUser, db: DbSession):
    """"Join with partner". Holds your spot for 15 minutes: pay the deposit (100 EGP x 2) with
    POST /checkout `{"items":[{"kind":"tournament_deposit","id": <team id>}]}`.
    The rest is paid later with `kind: tournament_balance`."""
    return tournaments.my_team_read(tournaments.register_team(db, user, tournament_id, data.partner_id), user)


@router.get("/me/tournaments", response_model=list[MyTeam])
def my_tournaments(user: CurrentUser, db: DbSession):
    """Teams I'm in, with what's left to pay."""
    return [tournaments.my_team_read(t, user) for t in tournaments.my_teams(db, user)]


@router.post("/tournament-teams/{team_id}/withdraw", response_model=MyTeam)
def withdraw(team_id: int, user: CurrentUser, db: DbSession, provider: Provider):
    """Captain withdraws or partner declines, until registration closes. Full refund."""
    return tournaments.my_team_read(tournaments.withdraw(db, user, team_id, provider), user)


class RatingChangeRead(BaseModel):
    old_rating: float
    new_rating: float
    reason: str
    created_at: datetime


@router.get("/me/rating-history", response_model=list[RatingChangeRead])
def my_rating_history(user: CurrentUser, db: DbSession):
    """Why my rating changed ("1st place in Winter Cup: 4.2 -> 4.5")."""
    return tournaments.rating_history(db, user)


# ---------- admin ----------

admin = APIRouter(
    prefix="/admin/tournaments",
    tags=["admin: tournaments"],
    dependencies=[Depends(require_roles(Role.admin))],
)


@admin.post("", response_model=TournamentDetail, status_code=status.HTTP_201_CREATED)
def create_tournament(data: TournamentCreate, db: DbSession):
    return tournaments.detail(tournaments.create(db, data), clock.now())


@admin.patch("/{tournament_id}", response_model=TournamentDetail)
def update_tournament(tournament_id: int, data: TournamentUpdate, db: DbSession):
    t = tournaments.update_tournament(db, tournaments.get(db, tournament_id), data)
    return tournaments.detail(t, clock.now())


@admin.get("/{tournament_id}/teams", response_model=list[AdminTeam])
def all_teams(tournament_id: int, db: DbSession):
    """Every team with its payment status (who still owes the balance)."""
    return [tournaments.admin_team(t) for t in tournaments.get(db, tournament_id).teams]


@admin.post("/{tournament_id}/results", response_model=TournamentDetail)
def enter_results(tournament_id: int, data: ResultsIn, db: DbSession):
    """1st / 2nd / 3rd. Winners' ratings go up automatically (+0.3 / +0.2 / +0.1, max 7.0).
    Can only be done once."""
    t = tournaments.record_results(db, tournaments.get(db, tournament_id), data)
    return tournaments.detail(t, clock.now())


@admin.post("/{tournament_id}/cancel", response_model=TournamentDetail)
def cancel_tournament(tournament_id: int, db: DbSession, provider: Provider):
    """Cancels the tournament and refunds every team in full."""
    t = tournaments.cancel_tournament(db, tournaments.get(db, tournament_id), provider)
    return tournaments.detail(t, clock.now())
