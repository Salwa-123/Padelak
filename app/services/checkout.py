"""One checkout for everything the player pays for.

    POST /checkout           -> Order for court bookings and coach sessions
    POST /cart/checkout      -> Order for shop products (+ delivery)
    POST /orders/{id}/pay    -> charges the saved card; on success every item is confirmed
    refunds                  -> refund_order_item()

Each kind of item plugs in through an ItemHandler, so new phases only add a handler.
"""

import logging
from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta
from typing import Protocol
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
from sqlalchemy import and_, or_, select, update
from sqlalchemy.orm import Session

from app.core import clock
from app.core.config import settings
from app.models.payment import (
    Order,
    OrderItem,
    OrderItemKind,
    OrderItemStatus,
    OrderStatus,
    Payment,
    PaymentStatus,
    Refund,
)
from app.models.coach import CoachSession
from app.models.reservation import Reservation, ReservationStatus
from app.models.user import User
from app.payments.base import CardSaved, PaymentProvider, PaymentUpdate
from app.services import payment_methods
from app.services.shop_stock import ProductItem
from app.services.tournament_items import TournamentBalanceItem, TournamentDepositItem

log = logging.getLogger(__name__)

REFERENCE_PREFIX = "padelak-payment-"


def payment_reference(payment_id: int) -> str:
    return f"{REFERENCE_PREFIX}{payment_id}"


# ---------- item handlers ----------


class ItemHandler(Protocol):
    def ensure_payable(self, db: Session, item: OrderItem, now: datetime) -> None:
        """Right before charging: raise if it can't be bought now; set aside stock / extend holds."""

    def release(self, db: Session, item: OrderItem, now: datetime) -> None:
        """The charge failed: undo whatever ensure_payable set aside."""

    def can_confirm(self, db: Session, item: OrderItem, now: datetime) -> bool:
        """After a successful charge: can we still deliver it?"""

    def confirm(self, db: Session, item: OrderItem, now: datetime) -> None:
        """Marks it paid (e.g. booking -> confirmed)."""


class HeldBookingItem:
    """Court reservations and coach sessions work the same way: a time slot is held
    as `pending_payment` until paid, then becomes `confirmed`."""

    model: type = Reservation
    label = "Booking"

    def title(self, booking) -> str:
        raise NotImplementedError

    def _get(self, db: Session, ref_id: int):
        b = db.get(self.model, ref_id)
        if b is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"{self.label} not found")
        return b

    def _check_held(self, b, now: datetime) -> None:
        if b.status == ReservationStatus.confirmed:
            raise HTTPException(status.HTTP_409_CONFLICT, "This booking is already paid")
        if b.status != ReservationStatus.pending_payment or b.expires_at <= now:
            raise HTTPException(
                status.HTTP_409_CONFLICT, "This booking is no longer held. Please book again."
            )

    def describe(self, db: Session, user: User, ref_id: int, now: datetime) -> tuple[str, int]:
        b = self._get(db, ref_id)
        if b.user_id != user.id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"{self.label} not found")
        self._check_held(b, now)
        return self.title(b), b.price_piasters

    def ensure_payable(self, db, item, now):
        b = self._get(db, item.ref_id)
        self._check_held(b, now)
        # Make sure the slot can't be released while the card is being charged.
        extended = now + timedelta(minutes=settings.payment_hold_extension_minutes)
        if b.expires_at < extended:
            b.expires_at = extended

    def release(self, db, item, now):
        pass  # the hold simply runs out as normal

    def can_confirm(self, db, item, now):
        # Still pending => its slots were never released, so it's safe to confirm.
        return self._get(db, item.ref_id).status == ReservationStatus.pending_payment

    def confirm(self, db, item, now):
        b = self._get(db, item.ref_id)
        b.status = ReservationStatus.confirmed
        b.expires_at = None


def _when(b, tz_name: str) -> str:
    start = b.starts_at.astimezone(ZoneInfo(tz_name))
    minutes = int((b.ends_at - b.starts_at).total_seconds() // 60)
    return f"{start:%a %d %b %H:%M} ({minutes} min)"


class CourtReservationItem(HeldBookingItem):
    model = Reservation
    label = "Reservation"

    def title(self, r: Reservation) -> str:
        club = r.court.club
        return f"{r.court.name}, {club.name}, {_when(r, club.timezone)}"


class CoachSessionItem(HeldBookingItem):
    model = CoachSession
    label = "Coaching session"

    def title(self, s: CoachSession) -> str:
        return f"Coaching with {s.coach.user.name}, {s.club.name}, {_when(s, s.club.timezone)}"


BOOKINGS: dict[OrderItemKind, HeldBookingItem] = {
    OrderItemKind.court_reservation: CourtReservationItem(),
    OrderItemKind.coach_session: CoachSessionItem(),
}

# Things bought through POST /checkout (one each). Shop products go through the cart instead.
CHECKOUT_ITEMS = {
    **BOOKINGS,
    OrderItemKind.tournament_deposit: TournamentDepositItem(),
    OrderItemKind.tournament_balance: TournamentBalanceItem(),
}

HANDLERS: dict[OrderItemKind, ItemHandler] = {
    **CHECKOUT_ITEMS,
    OrderItemKind.product: ProductItem(),
}


def _release_all(db: Session, items: Iterable[OrderItem], now: datetime) -> None:
    for item in items:
        HANDLERS[item.kind].release(db, item, now)


# ---------- orders ----------


def get_own_order(db: Session, user: User, order_id: int) -> Order:
    order = db.get(Order, order_id)
    if order is None or order.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Order not found")
    return order


def list_orders(db: Session, user: User) -> list[Order]:
    return list(
        db.scalars(select(Order).where(Order.user_id == user.id).order_by(Order.id.desc()))
    )


def cancel_unpaid_orders_with(db: Session, user_id: int, keys: list[tuple[OrderItemKind, int]]) -> None:
    """Opening checkout again for the same things replaces the older unpaid order."""
    same_items = or_(*(and_(OrderItem.kind == k, OrderItem.ref_id == r) for k, r in keys))
    for old in db.scalars(
        select(Order)
        .join(Order.items)
        .where(Order.user_id == user_id, Order.status == OrderStatus.pending, same_items)
    ).unique():
        old.status = OrderStatus.cancelled


def create_order(db: Session, user: User, keys: list[tuple[OrderItemKind, int]]) -> Order:
    """Checkout for court reservations, coach sessions and tournament fees."""
    now = clock.now()
    if len(set(keys)) != len(keys):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The same item is listed twice")

    order = Order(user_id=user.id, status=OrderStatus.pending, currency=settings.currency)
    for kind, ref_id in keys:
        description, price = CHECKOUT_ITEMS[kind].describe(db, user, ref_id, now)
        order.items.append(
            OrderItem(
                kind=kind,
                ref_id=ref_id,
                description=description,
                quantity=1,
                unit_price_piasters=price,
                amount_piasters=price,
            )
        )
    order.total_piasters = sum(i.amount_piasters for i in order.items)

    cancel_unpaid_orders_with(db, user.id, keys)
    db.add(order)
    db.commit()
    db.refresh(order)
    return order


def pay_order(
    db: Session, user: User, order_id: int, pm_id: int | None, provider: PaymentProvider
) -> Order:
    order = get_own_order(db, user, order_id)
    if order.status == OrderStatus.paid:
        raise HTTPException(status.HTTP_409_CONFLICT, "This order is already paid")
    if order.status != OrderStatus.pending:
        raise HTTPException(status.HTTP_409_CONFLICT, f"This order is {order.status.value}")
    card = payment_methods.for_payment(db, user, pm_id)
    now = clock.now()

    # Lock: only one request can move the order from pending to processing,
    # so tapping "Pay now" twice can never charge twice.
    locked = db.execute(
        update(Order)
        .where(Order.id == order.id, Order.status == OrderStatus.pending)
        .values(status=OrderStatus.processing)
        .execution_options(synchronize_session=False)
    )
    if locked.rowcount != 1:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "This order is already being paid")
    db.refresh(order)

    try:
        for item in order.items:
            HANDLERS[item.kind].ensure_payable(db, item, now)
    except HTTPException:
        db.rollback()  # undo the lock and anything already set aside
        order = db.get(Order, order_id)
        order.status = OrderStatus.cancelled
        db.commit()
        raise

    payment = Payment(
        order_id=order.id,
        payment_method_id=card.id,
        provider=provider.name,
        amount_piasters=order.total_piasters,
        currency=order.currency,
        status=PaymentStatus.pending,
    )
    db.add(payment)
    db.commit()  # saves the lock, set-aside stock / holds and the payment record before calling out

    try:
        result = provider.charge(
            token=card.provider_token,
            amount_piasters=payment.amount_piasters,
            currency=payment.currency,
            reference=payment_reference(payment.id),
        )
    except Exception:
        log.exception("Charging payment %s failed", payment.id)
        # The payment stays "pending": if the provider did charge, its webhook settles it.
        _release_all(db, order.items, now)
        order.status = OrderStatus.pending
        db.commit()
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            "Couldn't reach the payment provider. If you were charged it will be confirmed automatically.",
        )

    apply_payment_result(
        db, payment, result.status, result.provider_ref, result.failure_reason, provider
    )
    db.commit()
    db.refresh(order)

    if payment.status == PaymentStatus.failed:
        raise HTTPException(
            status.HTTP_402_PAYMENT_REQUIRED, f"Payment failed: {payment.failure_reason}"
        )
    return order


def apply_payment_result(
    db: Session,
    payment: Payment,
    outcome: str,
    provider_ref: str | None,
    failure_reason: str | None,
    provider: PaymentProvider,
) -> None:
    """Records what the provider said about a payment. Safe to call more than once."""
    if payment.status != PaymentStatus.pending:
        return
    if provider_ref:
        payment.provider_ref = provider_ref
    order = payment.order
    now = clock.now()

    if outcome == "succeeded":
        payment.status = PaymentStatus.succeeded
        deliverable = order.status in (OrderStatus.pending, OrderStatus.processing) and all(
            HANDLERS[i.kind].can_confirm(db, i, now) for i in order.items
        )
        if deliverable:
            for i in order.items:
                HANDLERS[i.kind].confirm(db, i, now)
            order.status = OrderStatus.paid
            order.paid_at = now
        else:
            # Paid but we can't deliver (e.g. a late payment after the slot was released,
            # or the order was already paid another way): give the money back.
            if order.status in (OrderStatus.pending, OrderStatus.processing):
                _release_all(db, order.items, now)
                order.status = OrderStatus.cancelled
            _refund(db, provider, payment, payment.amount_piasters, None, "Could not confirm the order")
    elif outcome == "failed":
        payment.status = PaymentStatus.failed
        payment.failure_reason = (failure_reason or "Payment failed")[:255]
        if order.status == OrderStatus.processing:
            _release_all(db, order.items, now)
            order.status = OrderStatus.pending
    # "pending": wait for the webhook.


# ---------- refunds ----------


def _refund(
    db: Session,
    provider: PaymentProvider,
    payment: Payment,
    amount: int,
    item: OrderItem | None,
    reason: str,
) -> Refund:
    result = provider.refund(provider_ref=payment.provider_ref, amount_piasters=amount)
    refund = Refund(
        payment_id=payment.id,
        order_item_id=item.id if item else None,
        amount_piasters=amount,
        status=PaymentStatus(result.status),
        provider_ref=result.provider_ref,
        reason=reason,
    )
    db.add(refund)
    if result.status == "failed":
        log.error("Refund for payment %s failed: %s", payment.id, result.failure_reason)
    return refund


def refund_order_item(
    db: Session, provider: PaymentProvider, item: OrderItem, reason: str, extra_piasters: int = 0
) -> Refund:
    """Refunds one paid line (doesn't commit). `extra_piasters` adds e.g. the delivery fee."""
    order = item.order
    payment = next(p for p in order.payments if p.status == PaymentStatus.succeeded)
    refund = _refund(db, provider, payment, item.amount_piasters + extra_piasters, item, reason)
    if refund.status == PaymentStatus.failed:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, "The refund couldn't be processed. Please try again."
        )
    item.status = OrderItemStatus.refunded
    all_refunded = all(i.status == OrderItemStatus.refunded for i in order.items)
    order.status = OrderStatus.refunded if all_refunded else OrderStatus.partially_refunded
    return refund


def refund_item(
    db: Session, provider: PaymentProvider, kind: OrderItemKind, ref_id: int, reason: str
) -> Refund | None:
    """Refunds the paid line for a unique thing (e.g. a reservation). None if it was never paid."""
    item = db.scalar(
        select(OrderItem)
        .join(OrderItem.order)
        .where(
            OrderItem.kind == kind,
            OrderItem.ref_id == ref_id,
            OrderItem.status == OrderItemStatus.active,
            Order.status.in_([OrderStatus.paid, OrderStatus.partially_refunded]),
        )
    )
    if item is None:
        return None
    return refund_order_item(db, provider, item, reason)


# ---------- webhooks ----------


def handle_webhook(
    db: Session, provider: PaymentProvider, headers: Mapping[str, str], body: bytes
) -> None:
    """Raises InvalidWebhook if the request isn't genuinely from the provider."""
    event = provider.parse_webhook(headers, body)
    if isinstance(event, CardSaved):
        payment_methods.save_card(db, provider.name, event)
    elif isinstance(event, PaymentUpdate):
        if not event.reference.startswith(REFERENCE_PREFIX):
            return
        try:
            payment_id = int(event.reference.removeprefix(REFERENCE_PREFIX))
        except ValueError:
            return
        payment = db.get(Payment, payment_id)
        if payment is None or payment.provider != provider.name:
            return
        apply_payment_result(
            db, payment, event.status, event.provider_ref, event.failure_reason, provider
        )
        db.commit()
