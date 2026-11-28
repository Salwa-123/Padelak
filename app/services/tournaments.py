"""Tournaments: register a team with a partner, pay deposit then balance, results and ratings.

Money (per team of 2, paid by the captain through checkout):
    deposit = deposit_per_player x 2      (100 EGP x 2) when registering
    balance = (price - deposit) x 2       before balance_due_at
Withdrawing before registration closes refunds everything paid.
Results (entered by an admin) raise winners' ratings: 1st +0.3, 2nd +0.2, 3rd +0.1, max 7.0.
"""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import clock
from app.core.config import settings
from app.models.club import Club
from app.models.payment import OrderItemKind
from app.models.tournament import (
    RatingChange,
    TeamStatus,
    Tournament,
    TournamentCategory,
    TournamentEntryPlayer,
    TournamentStatus,
    TournamentTeam,
)
from app.models.user import Gender, User
from app.payments.base import PaymentProvider
from app.schemas.coach import ClubRef
from app.schemas.partners import PlayerBrief
from app.schemas.tournament import (
    AdminTeam,
    LatestWinners,
    MyTeam,
    PodiumPlace,
    ResultsIn,
    TeamPublic,
    TournamentCard,
    TournamentCreate,
    TournamentDetail,
    TournamentUpdate,
)
from app.services import checkout
from app.services.tournament_items import balance_total, deposit_total

REGISTERED = (TeamStatus.deposit_paid, TeamStatus.fully_paid)


def _conflict(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, detail)


def _bad(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail)


def _tz(t: Tournament) -> ZoneInfo:
    return ZoneInfo(t.club.timezone if t.club else settings.default_timezone)


def _registration_open(t: Tournament, now: datetime) -> bool:
    return t.status == TournamentStatus.upcoming and now < t.registration_closes_at and t.teams_count < t.max_teams


# ---------- shapes ----------


def card(t: Tournament, now: datetime) -> TournamentCard:
    tz = _tz(t)
    return TournamentCard(
        id=t.id,
        name=t.name,
        category=t.category,
        status=t.status,
        club=ClubRef.model_validate(t.club) if t.club else None,
        starts_at=t.starts_at.astimezone(tz),
        registration_closes_at=t.registration_closes_at.astimezone(tz),
        registration_open=_registration_open(t, now),
        prize_description=t.prize_description,
        prize_pool_piasters=t.prize_pool_piasters,
        deposit_per_player_piasters=t.deposit_per_player_piasters,
        price_per_player_piasters=t.price_per_player_piasters,
        max_teams=t.max_teams,
        spots_left=max(t.max_teams - t.teams_count, 0),
    )


def _players(team: TournamentTeam) -> list[PlayerBrief]:
    return [PlayerBrief.model_validate(team.captain), PlayerBrief.model_validate(team.partner)]


def _podium(t: Tournament) -> list[PodiumPlace]:
    placed = sorted((tm for tm in t.teams if tm.place), key=lambda tm: tm.place)
    return [PodiumPlace(place=tm.place, team_id=tm.id, players=_players(tm)) for tm in placed]


def detail(t: Tournament, now: datetime) -> TournamentDetail:
    return TournamentDetail(
        **card(t, now).model_dump(),
        description=t.description,
        balance_due_at=t.balance_due_at.astimezone(_tz(t)),
        min_rating=t.min_rating,
        max_rating=t.max_rating,
        teams=[TeamPublic(id=tm.id, players=_players(tm), place=tm.place) for tm in t.teams if tm.status in REGISTERED],
        podium=_podium(t),
    )


def my_team_read(team: TournamentTeam, user: User) -> MyTeam:
    t = team.tournament
    tz = _tz(t)
    return MyTeam(
        id=team.id,
        tournament_id=t.id,
        tournament_name=t.name,
        tournament_starts_at=t.starts_at.astimezone(tz),
        captain=PlayerBrief.model_validate(team.captain),
        partner=PlayerBrief.model_validate(team.partner),
        i_pay=team.captain_id == user.id,
        status=team.status,
        deposit_due_piasters=deposit_total(team) if team.status == TeamStatus.pending_deposit else 0,
        balance_due_piasters=balance_total(team) if team.status in (TeamStatus.pending_deposit, TeamStatus.deposit_paid) else 0,
        balance_due_at=t.balance_due_at.astimezone(tz),
        pay_deposit_by=team.expires_at.astimezone(tz) if team.status == TeamStatus.pending_deposit and team.expires_at else None,
        place=team.place,
    )


def admin_team(team: TournamentTeam) -> AdminTeam:
    return AdminTeam(
        id=team.id,
        captain=PlayerBrief.model_validate(team.captain),
        partner=PlayerBrief.model_validate(team.partner),
        status=team.status,
        place=team.place,
    )


# ---------- spots ----------


def _free_spot(db: Session, team: TournamentTeam) -> None:
    """Removes the players' entries and gives the spot back (doesn't commit).
    One UPDATE per team, so several teams freed together are all counted."""
    team.entries.clear()
    db.execute(
        update(Tournament)
        .where(Tournament.id == team.tournament_id)
        .values(teams_count=Tournament.teams_count - 1)
        .execution_options(synchronize_session=False)
    )
    db.expire(team.tournament, ["teams_count"])


def expire_stale(db: Session, now: datetime) -> None:
    stale = db.scalars(
        select(TournamentTeam).where(
            TournamentTeam.status == TeamStatus.pending_deposit, TournamentTeam.expires_at <= now
        )
    ).all()
    for team in stale:
        team.status = TeamStatus.expired
        _free_spot(db, team)
    db.flush()


# ---------- players ----------


def get(db: Session, tournament_id: int) -> Tournament:
    t = db.get(Tournament, tournament_id)
    if t is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tournament not found")
    return t


def list_tournaments(db: Session, which: str, limit: int) -> list[TournamentCard]:
    now = clock.now()
    expire_stale(db, now)
    db.commit()
    if which == "upcoming":
        q = select(Tournament).where(Tournament.status == TournamentStatus.upcoming).order_by(Tournament.starts_at)
    else:
        q = select(Tournament).where(Tournament.status == TournamentStatus.finished).order_by(Tournament.starts_at.desc())
    return [card(t, now) for t in db.scalars(q.limit(limit))]


def latest_winners(db: Session) -> LatestWinners | None:
    t = db.scalar(
        select(Tournament)
        .where(Tournament.status == TournamentStatus.finished)
        .order_by(Tournament.starts_at.desc())
        .limit(1)
    )
    if t is None:
        return None
    return LatestWinners(tournament_id=t.id, tournament_name=t.name, starts_at=t.starts_at.astimezone(_tz(t)), podium=_podium(t))


def _check_team_fits(t: Tournament, a: User, b: User) -> None:
    genders = {a.gender, b.gender}
    if t.category == TournamentCategory.women and genders != {Gender.female}:
        raise _bad("This is a women's tournament: both players must be women")
    if t.category == TournamentCategory.men and genders != {Gender.male}:
        raise _bad("This is a men's tournament: both players must be men")
    if t.category == TournamentCategory.mixed and genders != {Gender.female, Gender.male}:
        raise _bad("Mixed teams need one woman and one man")
    for p in (a, b):
        if t.min_rating is not None and p.rating < t.min_rating:
            raise _bad(f"{p.name}'s rating is below this tournament's minimum ({t.min_rating})")
        if t.max_rating is not None and p.rating > t.max_rating:
            raise _bad(f"{p.name}'s rating is above this tournament's maximum ({t.max_rating})")


def register_team(db: Session, user: User, tournament_id: int, partner_id: int) -> TournamentTeam:
    now = clock.now()
    expire_stale(db, now)
    t = get(db, tournament_id)
    if t.status != TournamentStatus.upcoming or now >= t.registration_closes_at:
        raise _conflict("Registration for this tournament is closed")
    if partner_id == user.id:
        raise _bad("Pick a partner other than yourself")
    partner = db.get(User, partner_id)
    if partner is None or not partner.is_active or not partner.open_to_play:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Partner not found")
    _check_team_fits(t, user, partner)

    already = db.scalar(
        select(TournamentEntryPlayer.user_id).where(
            TournamentEntryPlayer.tournament_id == t.id,
            TournamentEntryPlayer.user_id.in_([user.id, partner.id]),
        )
    )
    if already is not None:
        who = "You are" if already == user.id else f"{partner.name} is"
        raise _conflict(f"{who} already registered in this tournament")

    # Take a spot with one UPDATE so two teams can't both get the last one.
    taken = db.execute(
        update(Tournament)
        .where(
            Tournament.id == t.id,
            Tournament.status == TournamentStatus.upcoming,
            Tournament.teams_count < Tournament.max_teams,
        )
        .values(teams_count=Tournament.teams_count + 1)
        .execution_options(synchronize_session=False)
    )
    if taken.rowcount != 1:
        db.rollback()
        raise _conflict("This tournament is full")

    team = TournamentTeam(
        tournament_id=t.id,
        captain_id=user.id,
        partner_id=partner.id,
        status=TeamStatus.pending_deposit,
        expires_at=now + timedelta(minutes=settings.reservation_hold_minutes),
    )
    team.entries = [
        TournamentEntryPlayer(tournament_id=t.id, user_id=user.id),
        TournamentEntryPlayer(tournament_id=t.id, user_id=partner.id),
    ]
    db.add(team)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise _conflict("One of you is already registered in this tournament")
    db.refresh(team)
    db.refresh(t)
    return team


def my_teams(db: Session, user: User) -> list[TournamentTeam]:
    now = clock.now()
    expire_stale(db, now)
    db.commit()
    return list(
        db.scalars(
            select(TournamentTeam)
            .where(or_(TournamentTeam.captain_id == user.id, TournamentTeam.partner_id == user.id))
            .order_by(TournamentTeam.id.desc())
        )
    )


def _refund_team(db: Session, provider: PaymentProvider, team: TournamentTeam, reason: str) -> None:
    for kind in (OrderItemKind.tournament_deposit, OrderItemKind.tournament_balance):
        checkout.refund_item(db, provider, kind, team.id, reason)


def withdraw(db: Session, user: User, team_id: int, provider: PaymentProvider) -> TournamentTeam:
    """Captain withdraws, or partner declines. Everything paid is refunded to the captain."""
    team = db.get(TournamentTeam, team_id)
    if team is None or user.id not in (team.captain_id, team.partner_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Team not found")
    now = clock.now()
    if team.status not in (TeamStatus.pending_deposit, *REGISTERED):
        raise _conflict(f"This registration is already {team.status.value}")
    t = team.tournament
    if t.status != TournamentStatus.upcoming or now >= t.registration_closes_at:
        raise _conflict("Teams can withdraw until registration closes")
    who = "captain" if user.id == team.captain_id else "partner"
    _refund_team(db, provider, team, f"Team withdrawn by {who}")
    team.status = TeamStatus.cancelled
    team.expires_at = None
    _free_spot(db, team)
    db.commit()
    db.refresh(team)
    return team


# ---------- admin ----------


def create(db: Session, data: TournamentCreate) -> Tournament:
    if data.club_id is not None:
        club = db.get(Club, data.club_id)
        if club is None:
            raise _bad("Club not found")
    tz = ZoneInfo(db.get(Club, data.club_id).timezone if data.club_id else settings.default_timezone)

    def aware(dt: datetime | None) -> datetime | None:
        return dt.replace(tzinfo=tz) if dt is not None and dt.tzinfo is None else dt

    t = Tournament(
        **data.model_dump(exclude={"starts_at", "registration_closes_at", "balance_due_at"}),
        status=TournamentStatus.upcoming,
        starts_at=aware(data.starts_at),
        registration_closes_at=aware(data.registration_closes_at),
        balance_due_at=aware(data.balance_due_at) or aware(data.registration_closes_at),
        teams_count=0,
    )
    db.add(t)
    db.commit()
    db.refresh(t)
    return t


def update_tournament(db: Session, t: Tournament, data: TournamentUpdate) -> Tournament:
    changes = data.model_dump(exclude_unset=True)
    if changes.get("max_teams") is not None and changes["max_teams"] < t.teams_count:
        raise _conflict(f"{t.teams_count} teams are already registered")
    for field, value in changes.items():
        if value is None and field in ("name", "max_teams"):
            continue
        setattr(t, field, value)
    db.commit()
    db.refresh(t)
    return t


def cancel_tournament(db: Session, t: Tournament, provider: PaymentProvider) -> Tournament:
    if t.status != TournamentStatus.upcoming:
        raise _conflict(f"This tournament is already {t.status.value}")
    for team in t.teams:
        if team.status in (TeamStatus.pending_deposit, *REGISTERED):
            _refund_team(db, provider, team, "Tournament cancelled")
            team.status = TeamStatus.cancelled
            team.expires_at = None
            team.entries.clear()
    t.status = TournamentStatus.cancelled
    t.teams_count = 0
    db.commit()
    db.refresh(t)
    return t


def record_results(db: Session, t: Tournament, data: ResultsIn) -> Tournament:
    """Saves 1st/2nd/3rd and raises the winners' ratings. Can only be done once."""
    now = clock.now()
    if t.status != TournamentStatus.upcoming:
        raise _conflict(f"This tournament is already {t.status.value}")
    if now < t.starts_at:
        raise _conflict("Results can be entered once the tournament has started")

    order = [data.first_team_id, data.second_team_id, data.third_team_id]
    ids = [i for i in order if i is not None]
    if len(set(ids)) != len(ids):
        raise _bad("A team can only have one place")
    teams = {tm.id: tm for tm in t.teams}
    for team_id in ids:
        team = teams.get(team_id)
        if team is None or team.status not in REGISTERED:
            raise _bad(f"Team {team_id} isn't a registered team in this tournament")

    points = settings.tournament_rating_points
    for place, team_id in enumerate(order, start=1):
        if team_id is None:
            continue
        team = teams[team_id]
        team.place = place
        for player in (team.captain, team.partner):
            old = float(player.rating)
            new = round(min(settings.max_player_rating, old + points[place - 1]), 1)
            player.rating = new
            db.add(
                RatingChange(
                    user_id=player.id,
                    tournament_id=t.id,
                    old_rating=old,
                    new_rating=new,
                    reason=f"{_ordinal(place)} place in {t.name}",
                )
            )
    t.status = TournamentStatus.finished
    db.commit()
    db.refresh(t)
    return t


def _ordinal(n: int) -> str:
    return {1: "1st", 2: "2nd", 3: "3rd"}.get(n, f"{n}th")


def rating_history(db: Session, user: User) -> list[RatingChange]:
    return list(
        db.scalars(select(RatingChange).where(RatingChange.user_id == user.id).order_by(RatingChange.id.desc()))
    )
