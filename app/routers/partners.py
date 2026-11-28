from typing import Annotated, Literal

from fastapi import APIRouter, Query, status

from app.core import clock
from app.deps import CurrentUser, DbSession
from app.models.partners import GameMode, PartnerCategory
from app.schemas.partners import GameCreate, GameRead, InvitationCreate, InvitationRead, PlayerCard
from app.services import partners

Lat = Annotated[float | None, Query(ge=-90, le=90, description="Defaults to your saved location")]
Lng = Annotated[float | None, Query(ge=-180, le=180)]
Radius = Annotated[float, Query(gt=0, le=200)]

router = APIRouter(prefix="/partners", tags=["find partners"])


@router.get("/players", response_model=list[PlayerCard])
def find_players(
    user: CurrentUser,
    db: DbSession,
    category: PartnerCategory | None = None,
    lat: Lat = None,
    lng: Lng = None,
    radius_km: Radius = 20,
    min_rating: Annotated[float | None, Query(ge=1, le=7)] = None,
    max_rating: Annotated[float | None, Query(ge=1, le=7)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
):
    """Players who are open to play, closest first. category=women|men filters by gender."""
    point = partners.viewer_point(user, lat, lng)
    return partners.find_players(db, user, category, point, radius_km, min_rating, max_rating, limit)


@router.get("/games", response_model=list[GameRead])
def open_games(
    user: CurrentUser,
    db: DbSession,
    category: PartnerCategory | None = None,
    mode: GameMode | None = None,
    lat: Lat = None,
    lng: Lng = None,
    radius_km: Radius = 30,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    tournament_id: int | None = None,
):
    """Games looking for players ("Group of 4 - mixed, needs 1 more").
    `can_join` / `why_not` tell the app whether to show the Join button.
    Use tournament_id to find people looking for a partner for that tournament."""
    point = partners.viewer_point(user, lat, lng)
    return partners.list_games(db, user, category, mode, point, radius_km, limit, tournament_id)


@router.post("/games", response_model=GameRead, status_code=status.HTTP_201_CREATED)
def post_game(data: GameCreate, user: CurrentUser, db: DbSession):
    """Post a game. You're its first player."""
    post = partners.create_game(db, user, data)
    return partners.game_read(post, user, partners.viewer_point(user, None, None), clock.now())


@router.get("/games/{game_id}", response_model=GameRead)
def game(game_id: int, user: CurrentUser, db: DbSession):
    return partners.game_read(partners.get_game(db, game_id), user, partners.viewer_point(user, None, None), clock.now())


@router.post("/games/{game_id}/join", response_model=GameRead)
def join_game(game_id: int, user: CurrentUser, db: DbSession):
    post = partners.join(db, user, game_id)
    return partners.game_read(post, user, partners.viewer_point(user, None, None), clock.now())


@router.post("/games/{game_id}/leave", response_model=GameRead)
def leave_game(game_id: int, user: CurrentUser, db: DbSession):
    post = partners.leave(db, user, game_id)
    return partners.game_read(post, user, partners.viewer_point(user, None, None), clock.now())


@router.post("/games/{game_id}/cancel", response_model=GameRead)
def cancel_game(game_id: int, user: CurrentUser, db: DbSession):
    """Creator only. Pending invitations to it are cancelled too."""
    post = partners.cancel_game(db, user, game_id)
    return partners.game_read(post, user, partners.viewer_point(user, None, None), clock.now())


me = APIRouter(tags=["find partners"])


@me.get("/me/games", response_model=list[GameRead])
def my_games(user: CurrentUser, db: DbSession):
    point, now = partners.viewer_point(user, None, None), clock.now()
    return [partners.game_read(p, user, point, now) for p in partners.my_games(db, user)]


@me.post("/invitations", response_model=InvitationRead, status_code=status.HTTP_201_CREATED)
def invite_to_play(data: InvitationCreate, user: CurrentUser, db: DbSession):
    """"Invite to play". Add `game_id` to invite them into one of your games."""
    return partners.invitation_read(partners.invite(db, user, data.to_user_id, data.game_id, data.message))


@me.get("/me/invitations", response_model=list[InvitationRead])
def my_invitations(
    user: CurrentUser,
    db: DbSession,
    box: Literal["received", "sent"] = "received",
    pending_only: bool = True,
):
    return [partners.invitation_read(i) for i in partners.my_invitations(db, user, box, pending_only)]


@me.post("/invitations/{invitation_id}/accept", response_model=InvitationRead)
def accept(invitation_id: int, user: CurrentUser, db: DbSession):
    """Accepting an invitation to a game also joins you to that game."""
    return partners.invitation_read(partners.respond(db, user, invitation_id, accept=True))


@me.post("/invitations/{invitation_id}/decline", response_model=InvitationRead)
def decline(invitation_id: int, user: CurrentUser, db: DbSession):
    return partners.invitation_read(partners.respond(db, user, invitation_id, accept=False))


@me.post("/invitations/{invitation_id}/cancel", response_model=InvitationRead)
def cancel(invitation_id: int, user: CurrentUser, db: DbSession):
    """The sender takes the invitation back."""
    return partners.invitation_read(partners.cancel_invitation(db, user, invitation_id))
