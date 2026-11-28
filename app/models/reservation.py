import enum
from datetime import datetime

from sqlalchemy import Enum, ForeignKey, Integer, and_, func, or_
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base, UTCDateTime
from app.models.club import Court
from app.models.user import User


class ReservationStatus(str, enum.Enum):
    pending_payment = "pending_payment"  # slot is held until expires_at
    confirmed = "confirmed"  # paid (Phase 3)
    cancelled = "cancelled"
    expired = "expired"  # not paid in time


class Reservation(Base):
    __tablename__ = "reservations"

    id: Mapped[int] = mapped_column(primary_key=True)
    court_id: Mapped[int] = mapped_column(ForeignKey("courts.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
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

    court: Mapped[Court] = relationship()
    user: Mapped[User] = relationship()
    slots: Mapped[list["ReservationSlot"]] = relationship(
        back_populates="reservation", cascade="all, delete-orphan", lazy="selectin"
    )

    @staticmethod
    def is_active_at(now: datetime):
        """SQL condition: the reservation is currently holding its slot."""
        return or_(
            Reservation.status == ReservationStatus.confirmed,
            and_(
                Reservation.status == ReservationStatus.pending_payment,
                Reservation.expires_at > now,
            ),
        )


class ReservationSlot(Base):
    """One row per 30-minute block a reservation occupies.

    The primary key (court_id, starts_at) makes double booking impossible at the
    database level: two reservations can never own the same block of the same court.
    Rows are deleted when a reservation is cancelled or expires.
    """

    __tablename__ = "reservation_slots"

    court_id: Mapped[int] = mapped_column(ForeignKey("courts.id"), primary_key=True)
    starts_at: Mapped[datetime] = mapped_column(UTCDateTime, primary_key=True)
    reservation_id: Mapped[int] = mapped_column(ForeignKey("reservations.id"), index=True)

    reservation: Mapped[Reservation] = relationship(back_populates="slots")
