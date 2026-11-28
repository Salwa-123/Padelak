from typing import Annotated, Literal

from fastapi import APIRouter, Depends, status

from app.deps import CurrentUser, DbSession
from app.payments.base import PaymentProvider
from app.payments.provider import get_provider
from app.schemas.reservation import ReservationCreate, ReservationRead
from app.services import reservations

router = APIRouter(tags=["reservations"])


@router.post(
    "/reservations", response_model=ReservationRead, status_code=status.HTTP_201_CREATED
)
def reserve_court(data: ReservationCreate, user: CurrentUser, db: DbSession):
    """Holds the slot as `pending_payment` until `expires_at`. Payment comes in checkout."""
    r = reservations.create_reservation(
        db, user, data.court_id, data.starts_at, data.duration_minutes
    )
    return reservations.to_read(r)


@router.get("/me/reservations", response_model=list[ReservationRead])
def my_reservations(
    user: CurrentUser, db: DbSession, when: Literal["upcoming", "past"] = "upcoming"
):
    return [
        reservations.to_read(r)
        for r in reservations.my_reservations(db, user, upcoming=when == "upcoming")
    ]


@router.post("/reservations/{reservation_id}/cancel", response_model=ReservationRead)
def cancel_reservation(
    reservation_id: int,
    user: CurrentUser,
    db: DbSession,
    provider: Annotated[PaymentProvider, Depends(get_provider)],
):
    """Unpaid: always. Paid: full refund, up to 24 hours before the start."""
    r = reservations.cancel_reservation(db, user, reservation_id, provider)
    return reservations.to_read(r)
