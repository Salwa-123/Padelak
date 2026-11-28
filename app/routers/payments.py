from typing import Annotated

from fastapi import APIRouter, Depends, Response, status

from app.deps import CurrentUser, DbSession
from app.payments.base import PaymentProvider
from app.payments.provider import get_provider
from app.schemas.payment import (
    CardSetupStart,
    CheckoutIn,
    OrderRead,
    PayIn,
    PaymentMethodRead,
)
from app.services import checkout, payment_methods

Provider = Annotated[PaymentProvider, Depends(get_provider)]

cards = APIRouter(prefix="/me/payment-methods", tags=["payment methods"])


@cards.get("", response_model=list[PaymentMethodRead])
def my_cards(user: CurrentUser, db: DbSession):
    """Saved cards, default first ("Card **** 1234")."""
    return payment_methods.list_for(db, user)


@cards.post("/setup", response_model=CardSetupStart)
def start_card_setup(user: CurrentUser, provider: Provider):
    """Returns the payment provider's page where the player enters their card.
    Card numbers never reach Padelak: the provider sends us a token by webhook."""
    url, expires_at = payment_methods.start_setup(user, provider)
    return CardSetupStart(redirect_url=url, expires_at=expires_at)


@cards.post("/{pm_id}/default", response_model=PaymentMethodRead)
def make_default(pm_id: int, user: CurrentUser, db: DbSession):
    return payment_methods.set_default(db, user, pm_id)


@cards.delete("/{pm_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_card(pm_id: int, user: CurrentUser, db: DbSession):
    payment_methods.delete(db, user, pm_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


orders = APIRouter(tags=["checkout"])


@orders.post("/checkout", response_model=OrderRead, status_code=status.HTTP_201_CREATED)
def start_checkout(data: CheckoutIn, user: CurrentUser, db: DbSession):
    """The Checkout screen: what you're paying for and the total.
    Example: `{"items": [{"kind": "court_reservation", "id": 12}]}`"""
    return checkout.create_order(db, user, [(i.kind, i.id) for i in data.items])


@orders.post("/orders/{order_id}/pay", response_model=OrderRead)
def pay(order_id: int, user: CurrentUser, db: DbSession, provider: Provider, data: PayIn | None = None):
    """"Pay now". Uses the default card unless `payment_method_id` is given.
    402 = card declined (try another card), 409 = booking no longer held / already paid."""
    pm_id = data.payment_method_id if data else None
    return checkout.pay_order(db, user, order_id, pm_id, provider)


@orders.get("/orders/{order_id}", response_model=OrderRead)
def get_order(order_id: int, user: CurrentUser, db: DbSession):
    return checkout.get_own_order(db, user, order_id)


@orders.get("/me/orders", response_model=list[OrderRead])
def my_orders(user: CurrentUser, db: DbSession):
    return checkout.list_orders(db, user)
