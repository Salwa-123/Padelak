from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.partners import GameMode, GameStatus, InvitationStatus, PartnerCategory
from app.models.user import Gender
from app.schemas.coach import ClubRef


class PlayerBrief(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    photo_url: str | None
    gender: Gender | None
    rating: float


class PlayerCard(PlayerBrief):
    """"Player A - rating 4.2, 3 km away". Exact location is never shared."""

    matches_played: int
    city: str | None
    distance_km: float | None


class GameCreate(BaseModel):
    category: PartnerCategory
    mode: GameMode = GameMode.casual
    club_id: int | None = None
    tournament_id: int | None = Field(
        default=None, description="Looking for a partner for this tournament (sets mode=tournament)"
    )
    starts_at: datetime | None = Field(default=None, description="Optional. Without offset = Cairo time")
    spots_total: Literal[2, 4] = Field(default=4, description="Players in the game, including you")
    min_rating: float | None = Field(default=None, ge=1, le=7)
    max_rating: float | None = Field(default=None, ge=1, le=7)
    note: str | None = Field(default=None, max_length=300)

    @model_validator(mode="after")
    def rating_range(self):
        if self.min_rating is not None and self.max_rating is not None and self.min_rating > self.max_rating:
            raise ValueError("min_rating can't be higher than max_rating")
        return self


class GameRead(BaseModel):
    """"Group of 4 - mixed, needs 1 more"."""

    id: int
    creator: PlayerBrief
    category: PartnerCategory
    mode: GameMode
    status: GameStatus
    club: ClubRef | None
    tournament_id: int | None
    starts_at: datetime | None
    spots_total: int
    needs: int
    players: list[PlayerBrief]
    min_rating: float | None
    max_rating: float | None
    note: str | None
    distance_km: float | None
    can_join: bool
    why_not: str | None = Field(description="Why you can't join, if can_join is false")
    created_at: datetime


class InvitationCreate(BaseModel):
    to_user_id: int
    game_id: int | None = Field(default=None, description="Invite them to one of your games")
    message: str | None = Field(default=None, max_length=300)


class InvitationRead(BaseModel):
    id: int
    from_user: PlayerBrief
    to_user: PlayerBrief
    game_id: int | None
    message: str | None
    status: InvitationStatus
    created_at: datetime
    responded_at: datetime | None
