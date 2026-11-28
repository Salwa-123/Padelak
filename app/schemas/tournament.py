from datetime import datetime

from pydantic import BaseModel, Field, model_validator

from app.core.config import settings
from app.models.tournament import TeamStatus, TournamentCategory, TournamentStatus
from app.schemas.coach import ClubRef
from app.schemas.partners import PlayerBrief


class TournamentCard(BaseModel):
    """"Winter Cup - Dec 20, prize pool + trophies"."""

    id: int
    name: str
    category: TournamentCategory
    status: TournamentStatus
    club: ClubRef | None
    starts_at: datetime
    registration_closes_at: datetime
    registration_open: bool
    prize_description: str | None
    prize_pool_piasters: int | None
    deposit_per_player_piasters: int
    price_per_player_piasters: int
    max_teams: int
    spots_left: int


class TeamPublic(BaseModel):
    id: int
    players: list[PlayerBrief]
    place: int | None


class PodiumPlace(BaseModel):
    place: int
    team_id: int
    players: list[PlayerBrief]


class TournamentDetail(TournamentCard):
    description: str | None
    balance_due_at: datetime
    min_rating: float | None
    max_rating: float | None
    teams: list[TeamPublic] = Field(description="Registered teams (deposit paid)")
    podium: list[PodiumPlace] = Field(description="1st, 2nd, 3rd once results are in")


class LatestWinners(BaseModel):
    """"Last winners" on the Tournaments screen."""

    tournament_id: int
    tournament_name: str
    starts_at: datetime
    podium: list[PodiumPlace]


class TeamRegister(BaseModel):
    partner_id: int = Field(description="Your partner (a player who is open to play)")


class MyTeam(BaseModel):
    id: int
    tournament_id: int
    tournament_name: str
    tournament_starts_at: datetime
    captain: PlayerBrief
    partner: PlayerBrief
    i_pay: bool = Field(description="True if you're the captain (you pay for both)")
    status: TeamStatus
    deposit_due_piasters: int = Field(description="Pay now via checkout kind=tournament_deposit")
    balance_due_piasters: int = Field(description="Pay later via checkout kind=tournament_balance")
    balance_due_at: datetime
    pay_deposit_by: datetime | None
    place: int | None


# ---------- admin ----------


class TournamentCreate(BaseModel):
    name: str = Field(min_length=3, max_length=120, examples=["Winter Cup"])
    description: str | None = Field(default=None, max_length=2000)
    club_id: int | None = None
    category: TournamentCategory = TournamentCategory.open
    starts_at: datetime
    registration_closes_at: datetime
    balance_due_at: datetime | None = Field(default=None, description="Defaults to when registration closes")
    max_teams: int = Field(ge=2, le=256)
    deposit_per_player_piasters: int = Field(default=settings.tournament_deposit_per_player_piasters, gt=0)
    price_per_player_piasters: int = Field(gt=0, description="Full fee per player, including the deposit")
    prize_description: str | None = Field(default=None, max_length=255, examples=["Prize pool + trophies"])
    prize_pool_piasters: int | None = Field(default=None, ge=0)
    min_rating: float | None = Field(default=None, ge=1, le=7)
    max_rating: float | None = Field(default=None, ge=1, le=7)

    @model_validator(mode="after")
    def check(self):
        if self.price_per_player_piasters < self.deposit_per_player_piasters:
            raise ValueError("The full price can't be less than the deposit")
        if self.registration_closes_at > self.starts_at:
            raise ValueError("Registration must close before the tournament starts")
        if self.balance_due_at is not None and self.balance_due_at > self.starts_at:
            raise ValueError("The balance must be due before the tournament starts")
        if self.min_rating is not None and self.max_rating is not None and self.min_rating > self.max_rating:
            raise ValueError("min_rating can't be higher than max_rating")
        return self


class TournamentUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=3, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    prize_description: str | None = Field(default=None, max_length=255)
    prize_pool_piasters: int | None = Field(default=None, ge=0)
    max_teams: int | None = Field(default=None, ge=2, le=256)


class ResultsIn(BaseModel):
    first_team_id: int
    second_team_id: int | None = None
    third_team_id: int | None = None


class AdminTeam(BaseModel):
    id: int
    captain: PlayerBrief
    partner: PlayerBrief
    status: TeamStatus
    place: int | None
