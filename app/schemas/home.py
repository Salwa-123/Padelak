from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.club import CourtListItem
from app.schemas.coach import CoachCard
from app.schemas.page_media import PageMediaRead
from app.schemas.shop import ProductCard
from app.schemas.tournament import TournamentCard


class NextMatch(BaseModel):
    """"Next match: Sat 7 PM, Court A, 2 km away"."""

    kind: Literal["court", "coaching", "game", "tournament"]
    ref_id: int = Field(description="Reservation / session / game / tournament id")
    title: str
    starts_at: datetime
    place: str | None
    distance_km: float | None
    needs_payment: bool


class ToDo(BaseModel):
    unpaid_bookings: int = Field(description="Court bookings and coach sessions waiting for payment")
    tournament_payments_due: int
    pending_invitations: int
    cart_items: int


class HomePlayer(BaseModel):
    name: str
    photo_url: str | None
    rating: float
    matches_played: int


class HomeMedia(BaseModel):
    logo_url: str | None
    items: list[PageMediaRead]


class Home(BaseModel):
    greeting: str
    player: HomePlayer
    next_match: NextMatch | None
    to_do: ToDo
    featured_tournament: TournamentCard | None
    media: HomeMedia


class SearchResults(BaseModel):
    courts: list[CourtListItem]
    coaches: list[CoachCard]
    products: list[ProductCard]
    tournaments: list[TournamentCard]
