import enum
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    Enum,
    Float,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base, UTCDateTime
from app.models.club import Club
from app.models.user import User


class TournamentCategory(str, enum.Enum):
    open = "open"  # any two players
    women = "women"
    men = "men"
    mixed = "mixed"  # one woman + one man per team


class TournamentStatus(str, enum.Enum):
    upcoming = "upcoming"
    finished = "finished"
    cancelled = "cancelled"


class TeamStatus(str, enum.Enum):
    pending_deposit = "pending_deposit"  # spot held until expires_at
    deposit_paid = "deposit_paid"  # registered; balance still due
    fully_paid = "fully_paid"
    cancelled = "cancelled"  # withdrawn, declined by partner, or tournament cancelled
    expired = "expired"  # deposit not paid in time


class Tournament(Base):
    """e.g. "Winter Cup - Dec 20, prize pool + trophies"."""

    __tablename__ = "tournaments"
    __table_args__ = (
        CheckConstraint("deposit_per_player_piasters > 0", name="deposit_positive"),
        CheckConstraint("price_per_player_piasters >= deposit_per_player_piasters", name="price_covers_deposit"),
        CheckConstraint("teams_count >= 0 AND teams_count <= max_teams", name="teams_count_range"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str | None] = mapped_column(String(2000))
    club_id: Mapped[int | None] = mapped_column(ForeignKey("clubs.id"))
    category: Mapped[TournamentCategory] = mapped_column(Enum(TournamentCategory, native_enum=False, length=20))
    status: Mapped[TournamentStatus] = mapped_column(
        Enum(TournamentStatus, native_enum=False, length=20), default=TournamentStatus.upcoming, index=True
    )
    starts_at: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    registration_closes_at: Mapped[datetime] = mapped_column(UTCDateTime)
    balance_due_at: Mapped[datetime] = mapped_column(UTCDateTime)
    max_teams: Mapped[int] = mapped_column(Integer)
    # Updated with single UPDATE statements so the last spot can't be taken twice.
    teams_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    deposit_per_player_piasters: Mapped[int] = mapped_column(Integer)
    price_per_player_piasters: Mapped[int] = mapped_column(Integer)  # full fee incl. deposit
    prize_description: Mapped[str | None] = mapped_column(String(255))
    prize_pool_piasters: Mapped[int | None] = mapped_column(Integer)
    min_rating: Mapped[float | None] = mapped_column(Float)
    max_rating: Mapped[float | None] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now())

    club: Mapped[Club | None] = relationship(lazy="joined")
    teams: Mapped[list["TournamentTeam"]] = relationship(
        back_populates="tournament", lazy="selectin", order_by="TournamentTeam.id"
    )


class TournamentTeam(Base):
    """Two players. The captain registered the team and pays for both."""

    __tablename__ = "tournament_teams"
    __table_args__ = (
        UniqueConstraint("tournament_id", "place", name="uq_tournament_teams_tournament_id_place"),
        CheckConstraint("place IS NULL OR (place >= 1 AND place <= 3)", name="place_range"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tournament_id: Mapped[int] = mapped_column(ForeignKey("tournaments.id"), index=True)
    captain_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    partner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    status: Mapped[TeamStatus] = mapped_column(
        Enum(TeamStatus, native_enum=False, length=20), default=TeamStatus.pending_deposit, index=True
    )
    expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    place: Mapped[int | None] = mapped_column(Integer)  # 1, 2 or 3 once results are in
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now())

    tournament: Mapped[Tournament] = relationship(back_populates="teams")
    captain: Mapped[User] = relationship(foreign_keys=[captain_id], lazy="joined")
    partner: Mapped[User] = relationship(foreign_keys=[partner_id], lazy="joined")
    entries: Mapped[list["TournamentEntryPlayer"]] = relationship(
        back_populates="team", cascade="all, delete-orphan", lazy="selectin"
    )


class TournamentEntryPlayer(Base):
    """One row per player in a tournament: the unique key stops anyone being in two teams.
    Rows are removed when the team is cancelled or expires."""

    __tablename__ = "tournament_entry_players"
    __table_args__ = (
        UniqueConstraint("tournament_id", "user_id", name="uq_tournament_entry_players_tournament_id_user_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tournament_id: Mapped[int] = mapped_column(ForeignKey("tournaments.id"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    team_id: Mapped[int] = mapped_column(ForeignKey("tournament_teams.id"), index=True)

    team: Mapped[TournamentTeam] = relationship(back_populates="entries")


class RatingChange(Base):
    """History of every automatic rating change, so players can see why it moved."""

    __tablename__ = "rating_changes"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    tournament_id: Mapped[int | None] = mapped_column(ForeignKey("tournaments.id"))
    old_rating: Mapped[float] = mapped_column(Float)
    new_rating: Mapped[float] = mapped_column(Float)
    reason: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now())
