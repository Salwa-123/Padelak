from datetime import datetime, time

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Enum,
    Float,
    ForeignKey,
    Integer,
    String,
    Table,
    Time,
    and_,
    func,
    or_,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base, UTCDateTime
from app.models.club import Club
from app.models.reservation import ReservationStatus
from app.models.user import User

# Which clubs a coach teaches at ("Courts: Club A, B").
coach_clubs = Table(
    "coach_clubs",
    Base.metadata,
    Column("coach_id", ForeignKey("coach_profiles.id"), primary_key=True),
    Column("club_id", ForeignKey("clubs.id"), primary_key=True),
)


class CoachProfile(Base):
    __tablename__ = "coach_profiles"
    __table_args__ = (CheckConstraint("price_per_hour_piasters > 0", name="price_positive"),)

    id: Mapped[int] = mapped_column(primary_key=True)  # shown as "Coach #12"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), unique=True)
    bio: Mapped[str | None] = mapped_column(String(1000))
    years_experience: Mapped[int | None] = mapped_column(Integer)
    # The coach's price includes the court; the coach arranges it at their club.
    price_per_hour_piasters: Mapped[int] = mapped_column(Integer)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    # Average of player reviews (1-5), kept up to date when reviews change.
    rating_avg: Mapped[float | None] = mapped_column(Float)
    rating_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now())

    user: Mapped[User] = relationship(lazy="joined")
    clubs: Mapped[list[Club]] = relationship(secondary=coach_clubs, lazy="selectin", order_by=Club.name)
    availability: Mapped[list["CoachAvailability"]] = relationship(
        back_populates="coach",
        cascade="all, delete-orphan",
        lazy="selectin",
        order_by=lambda: [CoachAvailability.weekday, CoachAvailability.starts_at],
    )


class CoachAvailability(Base):
    """A weekly window when the coach takes sessions, e.g. Tuesday 16:00-20:00 at Club A."""

    __tablename__ = "coach_availability"
    __table_args__ = (
        CheckConstraint("weekday >= 0 AND weekday <= 6", name="weekday_range"),
        CheckConstraint("ends_at > starts_at", name="ends_after_start"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    coach_id: Mapped[int] = mapped_column(ForeignKey("coach_profiles.id"), index=True)
    club_id: Mapped[int] = mapped_column(ForeignKey("clubs.id"))
    weekday: Mapped[int] = mapped_column(Integer)  # 0 = Monday ... 6 = Sunday
    starts_at: Mapped[time] = mapped_column(Time)  # club local time
    ends_at: Mapped[time] = mapped_column(Time)

    coach: Mapped[CoachProfile] = relationship(back_populates="availability")
    club: Mapped[Club] = relationship(lazy="joined")


class CoachSession(Base):
    """A player's booked session with a coach. Same life cycle as a court reservation."""

    __tablename__ = "coach_sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    coach_id: Mapped[int] = mapped_column(ForeignKey("coach_profiles.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    club_id: Mapped[int] = mapped_column(ForeignKey("clubs.id"))
    starts_at: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    ends_at: Mapped[datetime] = mapped_column(UTCDateTime)
    status: Mapped[ReservationStatus] = mapped_column(
        Enum(ReservationStatus, native_enum=False, length=20),
        default=ReservationStatus.pending_payment,
        index=True,
    )
    price_piasters: Mapped[int] = mapped_column(Integer)
    expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    cancelled_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now())

    coach: Mapped[CoachProfile] = relationship()
    user: Mapped[User] = relationship()
    club: Mapped[Club] = relationship()
    slots: Mapped[list["CoachSessionSlot"]] = relationship(
        back_populates="session", cascade="all, delete-orphan", lazy="selectin"
    )

    @staticmethod
    def is_active_at(now: datetime):
        return or_(
            CoachSession.status == ReservationStatus.confirmed,
            and_(
                CoachSession.status == ReservationStatus.pending_payment,
                CoachSession.expires_at > now,
            ),
        )


class CoachSessionSlot(Base):
    """One row per 30-minute block of a coach's time: the primary key makes it
    impossible to book the same coach twice at the same time."""

    __tablename__ = "coach_session_slots"

    coach_id: Mapped[int] = mapped_column(ForeignKey("coach_profiles.id"), primary_key=True)
    starts_at: Mapped[datetime] = mapped_column(UTCDateTime, primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("coach_sessions.id"), index=True)

    session: Mapped[CoachSession] = relationship(back_populates="slots")
