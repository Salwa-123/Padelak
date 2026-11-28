"""The Home screen and the search box."""

from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, contains_eager

from app.core import clock
from app.core.config import settings
from app.models.club import Club, Court
from app.models.coach import CoachProfile, CoachSession
from app.models.page_media import Page
from app.models.partners import GameStatus, Invitation, InvitationStatus, MatchPost, MatchPostPlayer
from app.models.reservation import Reservation, ReservationStatus
from app.models.shop import CartItem
from app.models.tournament import TeamStatus, Tournament, TournamentStatus, TournamentTeam
from app.models.user import User
from app.schemas.home import Home, HomeMedia, HomePlayer, NextMatch, SearchResults, ToDo
from app.schemas.page_media import PageMediaRead
from app.services import coaches, courts, geo, page_media, shop, tournaments, users

Point = tuple[float, float] | None


def _distance(point: Point, club: Club | None) -> float | None:
    if point is None or club is None:
        return None
    return round(geo.distance_km(point[0], point[1], club.latitude, club.longitude), 1)


def _local(dt: datetime, club: Club | None) -> datetime:
    return dt.astimezone(ZoneInfo(club.timezone if club else settings.default_timezone))


def next_match(db: Session, user: User, point: Point, now: datetime) -> NextMatch | None:
    """The soonest thing on the player's calendar."""
    options: list[NextMatch] = []

    r = db.scalar(
        select(Reservation)
        .where(Reservation.user_id == user.id, Reservation.ends_at > now, Reservation.is_active_at(now))
        .order_by(Reservation.starts_at)
        .limit(1)
    )
    if r:
        club = r.court.club
        options.append(NextMatch(
            kind="court", ref_id=r.id, title=r.court.name, starts_at=_local(r.starts_at, club),
            place=club.name, distance_km=_distance(point, club),
            needs_payment=r.status == ReservationStatus.pending_payment,
        ))

    s = db.scalar(
        select(CoachSession)
        .where(CoachSession.user_id == user.id, CoachSession.ends_at > now, CoachSession.is_active_at(now))
        .order_by(CoachSession.starts_at)
        .limit(1)
    )
    if s:
        options.append(NextMatch(
            kind="coaching", ref_id=s.id, title=f"Coaching with {s.coach.user.name}",
            starts_at=_local(s.starts_at, s.club), place=s.club.name, distance_km=_distance(point, s.club),
            needs_payment=s.status == ReservationStatus.pending_payment,
        ))

    g = db.scalar(
        select(MatchPost)
        .join(MatchPostPlayer)
        .where(
            MatchPostPlayer.user_id == user.id,
            MatchPost.status != GameStatus.cancelled,
            MatchPost.starts_at > now,
        )
        .order_by(MatchPost.starts_at)
        .limit(1)
    )
    if g:
        options.append(NextMatch(
            kind="game", ref_id=g.id, title=f"{g.category.value.capitalize()} game ({g.players_count}/{g.spots_total} players)",
            starts_at=_local(g.starts_at, g.club), place=g.club.name if g.club else None,
            distance_km=_distance(point, g.club), needs_payment=False,
        ))

    t = db.scalar(
        select(TournamentTeam)
        .join(TournamentTeam.tournament)
        .where(
            or_(TournamentTeam.captain_id == user.id, TournamentTeam.partner_id == user.id),
            TournamentTeam.status.in_([TeamStatus.deposit_paid, TeamStatus.fully_paid]),
            Tournament.status == TournamentStatus.upcoming,
            Tournament.starts_at > now,
        )
        .order_by(Tournament.starts_at)
        .limit(1)
    )
    if t:
        tour = t.tournament
        options.append(NextMatch(
            kind="tournament", ref_id=tour.id, title=tour.name, starts_at=_local(tour.starts_at, tour.club),
            place=tour.club.name if tour.club else None, distance_km=_distance(point, tour.club),
            needs_payment=t.status == TeamStatus.deposit_paid and t.captain_id == user.id,
        ))

    return min(options, key=lambda m: m.starts_at, default=None)


def _count(db: Session, query) -> int:
    return db.scalar(select(func.count()).select_from(query.subquery()))


def to_do(db: Session, user: User, now: datetime) -> ToDo:
    unpaid = _count(db, select(Reservation.id).where(
        Reservation.user_id == user.id,
        Reservation.status == ReservationStatus.pending_payment,
        Reservation.expires_at > now,
    )) + _count(db, select(CoachSession.id).where(
        CoachSession.user_id == user.id,
        CoachSession.status == ReservationStatus.pending_payment,
        CoachSession.expires_at > now,
    ))
    tournament_due = _count(db, select(TournamentTeam.id).join(TournamentTeam.tournament).where(
        TournamentTeam.captain_id == user.id,
        Tournament.status == TournamentStatus.upcoming,
        or_(
            (TournamentTeam.status == TeamStatus.pending_deposit) & (TournamentTeam.expires_at > now),
            (TournamentTeam.status == TeamStatus.deposit_paid) & (Tournament.balance_due_at >= now),
        ),
    ))
    invites = _count(db, select(Invitation.id).where(
        Invitation.to_user_id == user.id, Invitation.status == InvitationStatus.pending
    ))
    cart = db.scalar(select(func.coalesce(func.sum(CartItem.quantity), 0)).where(CartItem.user_id == user.id))
    return ToDo(unpaid_bookings=unpaid, tournament_payments_due=tournament_due, pending_invitations=invites, cart_items=cart)


def home(db: Session, user: User, lat: float | None, lng: float | None) -> Home:
    now = clock.now()
    users.refresh_matches_played(db, user)
    point = (lat, lng) if lat is not None and lng is not None else (
        (user.latitude, user.longitude) if user.latitude is not None and user.longitude is not None else None
    )

    upcoming = db.scalar(
        select(Tournament)
        .where(Tournament.status == TournamentStatus.upcoming, Tournament.registration_closes_at > now)
        .order_by(Tournament.starts_at)
        .limit(1)
    )
    items, _ = page_media.list_for_page(db, Page.home)
    logos, _ = page_media.list_for_page(db, Page.branding)

    return Home(
        greeting=f"Hi {user.name.split()[0]}! Ready to play?",
        player=HomePlayer(name=user.name, photo_url=user.photo_url, rating=user.rating, matches_played=user.matches_played),
        next_match=next_match(db, user, point, now),
        to_do=to_do(db, user, now),
        featured_tournament=tournaments.card(upcoming, now) if upcoming else None,
        media=HomeMedia(
            logo_url=logos[0].url if logos else None,
            items=[PageMediaRead.model_validate(m) for m in items],
        ),
    )


def search(db: Session, q: str, point: Point, limit: int = 5) -> SearchResults:
    """The "Search..." box: courts/clubs, coaches, products and tournaments matching the text."""
    like = f"%{q.strip().lower()}%"
    now = clock.now()

    court_rows = db.scalars(
        select(Court)
        .join(Court.club)
        .options(contains_eager(Court.club))
        .where(
            Court.is_active, Club.is_active,
            or_(func.lower(Club.name).like(like), func.lower(Club.city).like(like),
                func.lower(Club.address).like(like), func.lower(Court.name).like(like)),
        )
        .order_by(Club.name, Court.name)
        .limit(limit)
    ).unique()
    court_pairs = [(c, _distance(point, c.club)) for c in court_rows]

    coach_rows = db.scalars(
        select(CoachProfile)
        .join(CoachProfile.user)
        .where(CoachProfile.is_active, User.is_active, func.lower(User.name).like(like))
        .limit(limit)
    )
    products = shop.list_products(db, None, q, "newest", limit, 0)
    tour_rows = db.scalars(
        select(Tournament)
        .where(Tournament.status != TournamentStatus.cancelled, func.lower(Tournament.name).like(like))
        .order_by(Tournament.starts_at.desc())
        .limit(limit)
    )
    return SearchResults(
        courts=courts.list_items(db, court_pairs),
        coaches=[coaches.search_card(c) for c in coach_rows],
        products=products,
        tournaments=[tournaments.card(t, now) for t in tour_rows],
    )
