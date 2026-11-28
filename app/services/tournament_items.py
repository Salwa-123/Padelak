"""How tournament fees behave inside checkout.

    deposit  (100 EGP x 2 players) - paid when the team registers; holds the spot until paid
    balance  ((price - deposit) x 2) - paid later, before the tournament's balance deadline
The team captain (who registered the team) pays both.
"""

from datetime import datetime, timedelta

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.payment import OrderItem
from app.models.tournament import TeamStatus, TournamentStatus, TournamentTeam
from app.models.user import User

PLAYERS_PER_TEAM = 2


def deposit_total(team: TournamentTeam) -> int:
    return team.tournament.deposit_per_player_piasters * PLAYERS_PER_TEAM


def balance_total(team: TournamentTeam) -> int:
    t = team.tournament
    return (t.price_per_player_piasters - t.deposit_per_player_piasters) * PLAYERS_PER_TEAM


def _conflict(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, detail)


def _team(db: Session, ref_id: int) -> TournamentTeam:
    team = db.get(TournamentTeam, ref_id)
    if team is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Team not found")
    return team


def _own_team(db: Session, user: User, ref_id: int) -> TournamentTeam:
    team = _team(db, ref_id)
    if team.captain_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Team not found")
    return team


class TournamentDepositItem:
    def _check(self, team: TournamentTeam, now: datetime) -> None:
        if team.status in (TeamStatus.deposit_paid, TeamStatus.fully_paid):
            raise _conflict("The deposit is already paid")
        if team.status != TeamStatus.pending_deposit or team.expires_at <= now:
            raise _conflict("This registration is no longer held. Please register again.")

    def describe(self, db: Session, user: User, ref_id: int, now: datetime) -> tuple[str, int]:
        team = _own_team(db, user, ref_id)
        self._check(team, now)
        return (
            f"{team.tournament.name}: deposit for 2 players (with {team.partner.name})",
            deposit_total(team),
        )

    def ensure_payable(self, db: Session, item: OrderItem, now: datetime) -> None:
        team = _team(db, item.ref_id)
        self._check(team, now)
        extended = now + timedelta(minutes=settings.payment_hold_extension_minutes)
        if team.expires_at < extended:
            team.expires_at = extended

    def release(self, db: Session, item: OrderItem, now: datetime) -> None:
        pass

    def can_confirm(self, db: Session, item: OrderItem, now: datetime) -> bool:
        return _team(db, item.ref_id).status == TeamStatus.pending_deposit

    def confirm(self, db: Session, item: OrderItem, now: datetime) -> None:
        team = _team(db, item.ref_id)
        team.status = TeamStatus.fully_paid if balance_total(team) == 0 else TeamStatus.deposit_paid
        team.expires_at = None


class TournamentBalanceItem:
    def _check(self, team: TournamentTeam, now: datetime) -> None:
        if team.status == TeamStatus.fully_paid:
            raise _conflict("This team has already paid in full")
        if team.status == TeamStatus.pending_deposit:
            raise _conflict("Pay the deposit first")
        if team.status != TeamStatus.deposit_paid or team.tournament.status != TournamentStatus.upcoming:
            raise _conflict("This registration is no longer active")
        if now > team.tournament.balance_due_at:
            raise _conflict("The deadline for paying the rest has passed. Please contact the organiser.")

    def describe(self, db: Session, user: User, ref_id: int, now: datetime) -> tuple[str, int]:
        team = _own_team(db, user, ref_id)
        self._check(team, now)
        return f"{team.tournament.name}: remaining fee for 2 players", balance_total(team)

    def ensure_payable(self, db: Session, item: OrderItem, now: datetime) -> None:
        self._check(_team(db, item.ref_id), now)

    def release(self, db: Session, item: OrderItem, now: datetime) -> None:
        pass

    def can_confirm(self, db: Session, item: OrderItem, now: datetime) -> bool:
        return _team(db, item.ref_id).status == TeamStatus.deposit_paid

    def confirm(self, db: Session, item: OrderItem, now: datetime) -> None:
        _team(db, item.ref_id).status = TeamStatus.fully_paid
