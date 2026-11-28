from datetime import datetime, time

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Float,
    ForeignKey,
    Integer,
    String,
    Time,
    UniqueConstraint,
    false,
    func,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base, UTCDateTime


class Club(Base):
    """A padel venue, managed by a court owner. Has one or more courts."""

    __tablename__ = "clubs"
    __table_args__ = (
        CheckConstraint("latitude >= -90 AND latitude <= 90", name="latitude_range"),
        CheckConstraint("longitude >= -180 AND longitude <= 180", name="longitude_range"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    description: Mapped[str | None] = mapped_column(String(1000))
    address: Mapped[str | None] = mapped_column(String(255))
    city: Mapped[str] = mapped_column(String(100), index=True)
    latitude: Mapped[float] = mapped_column(Float)
    longitude: Mapped[float] = mapped_column(Float)
    phone: Mapped[str | None] = mapped_column(String(30))

    # Opening hours, the same every day, in the club's local time.
    # If closes_at <= opens_at the club closes after midnight (e.g. 08:00 -> 02:00).
    timezone: Mapped[str] = mapped_column(String(50), default="Africa/Cairo")
    opens_at: Mapped[time] = mapped_column(Time)
    closes_at: Mapped[time] = mapped_column(Time)

    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now())

    courts: Mapped[list["Court"]] = relationship(
        back_populates="club", order_by="Court.name", cascade="all, delete-orphan"
    )


class Court(Base):
    __tablename__ = "courts"
    __table_args__ = (
        UniqueConstraint("club_id", "name", name="uq_courts_club_id_name"),
        CheckConstraint("price_per_hour_piasters > 0", name="price_positive"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    club_id: Mapped[int] = mapped_column(ForeignKey("clubs.id"), index=True)
    name: Mapped[str] = mapped_column(String(50))
    is_indoor: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # Money is stored as whole piasters (100 piasters = 1 EGP) - never floats.
    price_per_hour_piasters: Mapped[int] = mapped_column(Integer)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    # Average of player reviews (1-5), kept up to date when reviews change.
    rating_avg: Mapped[float | None] = mapped_column(Float)
    rating_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")

    club: Mapped[Club] = relationship(back_populates="courts")
