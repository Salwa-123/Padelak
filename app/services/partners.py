"""Find partners: players open to play, open games ("needs 1 more") and invitations."""

from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import clock
from app.core.config import settings
from app.models.club import Club
from app.models.partners import (
    GameMode,
    GameStatus,
    Invitation,
    InvitationStatus,
    MatchPost,
    MatchPostPlayer,
    PartnerCategory,
)
from app.models.tournament import Tournament, TournamentStatus
from app.models.user import Gender, User
from app.schemas.coach import ClubRef
from app.schemas.partners import GameCreate, GameRead, InvitationRead, PlayerBrief, PlayerCard
from app.services import geo

GENDER_FOR = {PartnerCategory.women: Gender.female, PartnerCategory.men: Gender.male}
MAX_PENDING_INVITES = 20

Point = tuple[float, float] | None


def _bad(detail: str, code: int = status.HTTP_422_UNPROCESSABLE_CONTENT) -> HTTPException:
    return HTTPException(code, detail)


def viewer_point(user: User, lat: float | None, lng: float | None) -> Point:
    """The searcher's location: from the request (GPS) or their saved profile."""
    if lat is not None and lng is not None:
        return lat, lng
    if user.latitude is not None and user.longitude is not None:
        return user.latitude, user.longitude
    return None


def _distance(point: Point, lat: float | None, lng: float | None) -> float | None:
    if point is None or lat is None or lng is None:
        return None
    return round(geo.distance_km(point[0], point[1], lat, lng), 1)


# ---------- players ----------


def find_players(
    db: Session,
    user: User,
    category: PartnerCategory | None,
    point: Point,
    radius_km: float,
    min_rating: float | None,
    max_rating: float | None,
    limit: int,
) -> list[PlayerCard]:
    q = select(User).where(User.open_to_play, User.is_active, User.id != user.id)
    if category in GENDER_FOR:
        q = q.where(User.gender == GENDER_FOR[category])
    if min_rating is not None:
        q = q.where(User.rating >= min_rating)
    if max_rating is not None:
        q = q.where(User.rating <= max_rating)
    if point:
        min_lat, max_lat, min_lng, max_lng = geo.bounding_box(point[0], point[1], radius_km)
        q = q.where(User.latitude.between(min_lat, max_lat), User.longitude.between(min_lng, max_lng))

    cards = []
    for u in db.scalars(q):
        d = _distance(point, u.latitude, u.longitude)
        if point and (d is None or d > radius_km):
            continue
        cards.append(
            PlayerCard(
                id=u.id, name=u.name, photo_url=u.photo_url, gender=u.gender, rating=u.rating,
                matches_played=u.matches_played, city=u.city, distance_km=d,
            )
        )
    cards.sort(key=lambda c: (c.distance_km if c.distance_km is not None else 1e9, -c.rating, c.id))
    return cards[:limit]


# ---------- games ----------


def _why_cant_join(post: MatchPost, user: User, now: datetime) -> str | None:
    if any(p.user_id == user.id for p in post.players):
        return "You're already in this game"
    if post.status == GameStatus.cancelled:
        return "This game was cancelled"
    if post.status == GameStatus.full or post.players_count >= post.spots_total:
        return "This game is full"
    if post.starts_at is not None and post.starts_at <= now:
        return "This game has already started"
    needed = GENDER_FOR.get(post.category)
    if needed and user.gender != needed:
        return f"This game is for {post.category.value} only"
    if post.category == PartnerCategory.mixed:
        if user.gender is None:
            return "Set your gender in your profile to join mixed games"
        same = sum(1 for p in post.players if p.user.gender == user.gender)
        if same >= post.spots_total // 2:
            return f"This mixed game already has enough {'women' if user.gender == Gender.female else 'men'}"
    if post.min_rating is not None and user.rating < post.min_rating:
        return f"This game is for ratings {post.min_rating} and up"
    if post.max_rating is not None and user.rating > post.max_rating:
        return f"This game is for ratings up to {post.max_rating}"
    return None


def game_read(post: MatchPost, viewer: User, point: Point, now: datetime) -> GameRead:
    why = _why_cant_join(post, viewer, now)
    tz = ZoneInfo(post.club.timezone if post.club else settings.default_timezone)
    return GameRead(
        id=post.id,
        creator=PlayerBrief.model_validate(post.creator),
        category=post.category,
        mode=post.mode,
        status=post.status,
        club=ClubRef.model_validate(post.club) if post.club else None,
        tournament_id=post.tournament_id,
        starts_at=post.starts_at.astimezone(tz) if post.starts_at else None,
        spots_total=post.spots_total,
        needs=max(post.spots_total - post.players_count, 0),
        players=[PlayerBrief.model_validate(p.user) for p in post.players],
        min_rating=post.min_rating,
        max_rating=post.max_rating,
        note=post.note,
        distance_km=_distance(point, post.latitude, post.longitude),
        can_join=why is None,
        why_not=why,
        created_at=post.created_at,
    )


def create_game(db: Session, user: User, data: GameCreate) -> MatchPost:
    now = clock.now()
    needed = GENDER_FOR.get(data.category)
    if needed and user.gender != needed:
        raise _bad(f"Only {data.category.value} can post {data.category.value}'s games (check your profile's gender)")
    if data.category == PartnerCategory.mixed and user.gender is None:
        raise _bad("Set your gender in your profile to post mixed games")

    club = None
    if data.club_id is not None:
        club = db.get(Club, data.club_id)
        if club is None or not club.is_active:
            raise _bad("Club not found")
    mode = data.mode
    if data.tournament_id is not None:
        tournament = db.get(Tournament, data.tournament_id)
        if tournament is None or tournament.status != TournamentStatus.upcoming:
            raise _bad("Tournament not found")
        mode = GameMode.tournament
    starts_at = data.starts_at
    if starts_at is not None:
        if starts_at.tzinfo is None:
            starts_at = starts_at.replace(tzinfo=ZoneInfo(club.timezone if club else settings.default_timezone))
        if starts_at <= now:
            raise _bad("The game time has already passed")

    post = MatchPost(
        creator_id=user.id,
        category=data.category,
        mode=mode,
        status=GameStatus.open,
        club_id=club.id if club else None,
        tournament_id=data.tournament_id,
        starts_at=starts_at,
        spots_total=data.spots_total,
        players_count=1,
        min_rating=data.min_rating,
        max_rating=data.max_rating,
        note=data.note,
        latitude=club.latitude if club else user.latitude,
        longitude=club.longitude if club else user.longitude,
    )
    post.players = [MatchPostPlayer(user_id=user.id)]
    db.add(post)
    db.commit()
    db.refresh(post)
    return post


def list_games(
    db: Session,
    user: User,
    category: PartnerCategory | None,
    mode: GameMode | None,
    point: Point,
    radius_km: float,
    limit: int,
    tournament_id: int | None = None,
) -> list[GameRead]:
    now = clock.now()
    q = select(MatchPost).where(
        MatchPost.status == GameStatus.open,
        or_(MatchPost.starts_at.is_(None), MatchPost.starts_at > now),
    )
    if category:
        q = q.where(MatchPost.category == category)
    if mode:
        q = q.where(MatchPost.mode == mode)
    if tournament_id is not None:
        q = q.where(MatchPost.tournament_id == tournament_id)
    games = [game_read(p, user, point, now) for p in db.scalars(q.order_by(MatchPost.id.desc()).limit(500))]
    if point:
        games = [g for g in games if g.distance_km is None or g.distance_km <= radius_km]
        games.sort(key=lambda g: g.distance_km if g.distance_km is not None else 1e9)
    else:
        games.sort(key=lambda g: (g.starts_at is None, g.starts_at or g.created_at))
    return games[:limit]


def get_game(db: Session, game_id: int) -> MatchPost:
    post = db.get(MatchPost, game_id)
    if post is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Game not found")
    return post


def my_games(db: Session, user: User) -> list[MatchPost]:
    return list(
        db.scalars(
            select(MatchPost)
            .join(MatchPostPlayer)
            .where(MatchPostPlayer.user_id == user.id, MatchPost.status != GameStatus.cancelled)
            .order_by(MatchPost.starts_at.is_(None), MatchPost.starts_at, MatchPost.id.desc())
        )
    )


def join(db: Session, user: User, game_id: int) -> MatchPost:
    post = get_game(db, game_id)
    why = _why_cant_join(post, user, clock.now())
    if why:
        raise _bad(why, status.HTTP_409_CONFLICT)

    # Take a spot with one UPDATE: if two players tap "join" for the last spot, only one wins.
    taken = db.execute(
        update(MatchPost)
        .where(
            MatchPost.id == post.id,
            MatchPost.status == GameStatus.open,
            MatchPost.players_count < MatchPost.spots_total,
        )
        .values(players_count=MatchPost.players_count + 1)
        .execution_options(synchronize_session=False)
    )
    if taken.rowcount != 1:
        db.rollback()
        raise _bad("This game is full", status.HTTP_409_CONFLICT)
    db.add(MatchPostPlayer(post_id=post.id, user_id=user.id))
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise _bad("You're already in this game", status.HTTP_409_CONFLICT)
    db.refresh(post)
    if post.players_count >= post.spots_total:
        post.status = GameStatus.full
    db.commit()
    db.refresh(post)
    return post


def leave(db: Session, user: User, game_id: int) -> MatchPost:
    post = get_game(db, game_id)
    if post.creator_id == user.id:
        raise _bad("You created this game: cancel it instead", status.HTTP_409_CONFLICT)
    row = db.scalar(
        select(MatchPostPlayer).where(MatchPostPlayer.post_id == post.id, MatchPostPlayer.user_id == user.id)
    )
    if row is None:
        raise _bad("You're not in this game", status.HTTP_409_CONFLICT)
    db.delete(row)
    post.players_count -= 1
    if post.status == GameStatus.full:
        post.status = GameStatus.open
    db.commit()
    db.refresh(post)
    return post


def cancel_game(db: Session, user: User, game_id: int) -> MatchPost:
    post = get_game(db, game_id)
    if post.creator_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Game not found")
    post.status = GameStatus.cancelled
    now = clock.now()
    for inv in db.scalars(
        select(Invitation).where(Invitation.post_id == post.id, Invitation.status == InvitationStatus.pending)
    ):
        inv.status = InvitationStatus.cancelled
        inv.responded_at = now
    db.commit()
    db.refresh(post)
    return post


# ---------- invitations ----------


def invitation_read(inv: Invitation) -> InvitationRead:
    return InvitationRead(
        id=inv.id,
        from_user=PlayerBrief.model_validate(inv.from_user),
        to_user=PlayerBrief.model_validate(inv.to_user),
        game_id=inv.post_id,
        message=inv.message,
        status=inv.status,
        created_at=inv.created_at,
        responded_at=inv.responded_at,
    )


def invite(db: Session, user: User, to_user_id: int, game_id: int | None, message: str | None) -> Invitation:
    if to_user_id == user.id:
        raise _bad("You can't invite yourself")
    to = db.get(User, to_user_id)
    # Only players who are open to play can be invited (same people you can find).
    if to is None or not to.is_active or not to.open_to_play:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Player not found")

    if game_id is not None:
        post = get_game(db, game_id)
        if not any(p.user_id == user.id for p in post.players):
            raise _bad("You can only invite people to games you're in", status.HTTP_403_FORBIDDEN)
        why = _why_cant_join(post, to, clock.now())
        if why:
            raise _bad(f"{to.name} can't join: {why[0].lower()}{why[1:]}", status.HTTP_409_CONFLICT)

    pending = select(Invitation).where(
        Invitation.from_user_id == user.id, Invitation.status == InvitationStatus.pending
    )
    same_game = Invitation.post_id.is_(None) if game_id is None else Invitation.post_id == game_id
    if db.scalar(pending.where(Invitation.to_user_id == to.id, same_game)):
        raise _bad("You already invited this player", status.HTTP_409_CONFLICT)
    count = db.scalar(select(func.count()).select_from(pending.subquery()))
    if count >= MAX_PENDING_INVITES:
        raise _bad("Too many pending invitations. Wait for answers first.", status.HTTP_429_TOO_MANY_REQUESTS)

    inv = Invitation(from_user_id=user.id, to_user_id=to.id, post_id=game_id, message=message)
    db.add(inv)
    db.commit()
    db.refresh(inv)
    return inv


def my_invitations(db: Session, user: User, box: str, only_pending: bool) -> list[Invitation]:
    col = Invitation.to_user_id if box == "received" else Invitation.from_user_id
    q = select(Invitation).where(col == user.id)
    if only_pending:
        q = q.where(Invitation.status == InvitationStatus.pending)
    return list(db.scalars(q.order_by(Invitation.id.desc()).limit(100)))


def _pending_invitation(db: Session, inv_id: int, user_id: int, as_recipient: bool) -> Invitation:
    inv = db.get(Invitation, inv_id)
    if inv is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Invitation not found")
    owner = inv.to_user_id if as_recipient else inv.from_user_id
    if owner != user_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Invitation not found")
    if inv.status != InvitationStatus.pending:
        raise _bad(f"This invitation is already {inv.status.value}", status.HTTP_409_CONFLICT)
    return inv


def respond(db: Session, user: User, inv_id: int, accept: bool) -> Invitation:
    inv = _pending_invitation(db, inv_id, user.id, as_recipient=True)
    if accept and inv.post_id is not None:
        join(db, user, inv.post_id)  # raises (and keeps the invite pending) if they can't join
    inv.status = InvitationStatus.accepted if accept else InvitationStatus.declined
    inv.responded_at = clock.now()
    db.commit()
    db.refresh(inv)
    return inv


def cancel_invitation(db: Session, user: User, inv_id: int) -> Invitation:
    inv = _pending_invitation(db, inv_id, user.id, as_recipient=False)
    inv.status = InvitationStatus.cancelled
    inv.responded_at = clock.now()
    db.commit()
    db.refresh(inv)
    return inv
