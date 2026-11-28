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


class PartnerCategory(str, enum.Enum):
    women = "women"
    men = "men"
    mixed = "mixed"  # padel mixed: half women, half men
    friends = "friends"  # a group of friends, anyone welcome


class GameMode(str, enum.Enum):
    casual = "casual"
    tournament = "tournament"


class GameStatus(str, enum.Enum):
    open = "open"
    full = "full"
    cancelled = "cancelled"


class MatchPost(Base):
    """An open game looking for players, e.g. "Group of 4 - mixed, needs 1 more"."""

    __tablename__ = "match_posts"
    __table_args__ = (
        CheckConstraint("spots_total IN (2, 4)", name="spots_total_valid"),
        CheckConstraint("players_count >= 0 AND players_count <= spots_total", name="players_count_range"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    creator_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    category: Mapped[PartnerCategory] = mapped_column(Enum(PartnerCategory, native_enum=False, length=20), index=True)
    mode: Mapped[GameMode] = mapped_column(Enum(GameMode, native_enum=False, length=20), index=True)
    status: Mapped[GameStatus] = mapped_column(
        Enum(GameStatus, native_enum=False, length=20), default=GameStatus.open, index=True
    )
    club_id: Mapped[int | None] = mapped_column(ForeignKey("clubs.id"))
    # "Looking for a partner for the Winter Cup"
    tournament_id: Mapped[int | None] = mapped_column(ForeignKey("tournaments.id"), index=True)
    starts_at: Mapped[datetime | None] = mapped_column(UTCDateTime, index=True)
    spots_total: Mapped[int] = mapped_column(Integer, default=4)
    # Kept in sync with `players`; updated with a single UPDATE so the last spot can't be taken twice.
    players_count: Mapped[int] = mapped_column(Integer, default=1)
    min_rating: Mapped[float | None] = mapped_column(Float)
    max_rating: Mapped[float | None] = mapped_column(Float)
    note: Mapped[str | None] = mapped_column(String(300))
    # Where the game is (the club, or the creator's location when posting) - for distance.
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now())

    creator: Mapped[User] = relationship(lazy="joined")
    club: Mapped[Club | None] = relationship(lazy="joined")
    players: Mapped[list["MatchPostPlayer"]] = relationship(
        back_populates="post", cascade="all, delete-orphan", lazy="selectin", order_by="MatchPostPlayer.id"
    )


class MatchPostPlayer(Base):
    __tablename__ = "match_post_players"
    __table_args__ = (UniqueConstraint("post_id", "user_id", name="uq_match_post_players_post_id_user_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)  # increasing = join order
    post_id: Mapped[int] = mapped_column(ForeignKey("match_posts.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    joined_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now())

    post: Mapped[MatchPost] = relationship(back_populates="players")
    user: Mapped[User] = relationship(lazy="joined")


class InvitationStatus(str, enum.Enum):
    pending = "pending"
    accepted = "accepted"
    declined = "declined"
    cancelled = "cancelled"


class Invitation(Base):
    """"Invite to play": optionally for one of the sender's open games."""

    __tablename__ = "invitations"

    id: Mapped[int] = mapped_column(primary_key=True)
    from_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    to_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    post_id: Mapped[int | None] = mapped_column(ForeignKey("match_posts.id"), index=True)
    message: Mapped[str | None] = mapped_column(String(300))
    status: Mapped[InvitationStatus] = mapped_column(
        Enum(InvitationStatus, native_enum=False, length=20), default=InvitationStatus.pending, index=True
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now())
    responded_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    from_user: Mapped[User] = relationship(foreign_keys=[from_user_id], lazy="joined")
    to_user: Mapped[User] = relationship(foreign_keys=[to_user_id], lazy="joined")
    post: Mapped[MatchPost | None] = relationship()
