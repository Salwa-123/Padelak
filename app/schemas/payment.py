from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.payment import OrderItemKind, OrderItemStatus, OrderStatus, ShippingStatus


class PaymentMethodRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    brand: str
    last4: str
    exp_month: int
    exp_year: int
    is_default: bool


class CardSetupStart(BaseModel):
    redirect_url: str = Field(description="Open this page so the player can enter their card details")
    expires_at: datetime


class CheckoutItemIn(BaseModel):
    # Shop products are checked out from the cart: POST /cart/checkout
    kind: Literal[
        OrderItemKind.court_reservation,
        OrderItemKind.coach_session,
        OrderItemKind.tournament_deposit,
        OrderItemKind.tournament_balance,
    ]
    id: int = Field(description="Reservation id, coach session id, or tournament team id")


class CheckoutIn(BaseModel):
    items: list[CheckoutItemIn] = Field(min_length=1, max_length=20)


class OrderItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    kind: OrderItemKind
    ref_id: int
    description: str
    quantity: int
    unit_price_piasters: int
    amount_piasters: int
    status: OrderItemStatus


class OrderRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    status: OrderStatus
    total_piasters: int = Field(description="Items + delivery fee")
    currency: str
    items: list[OrderItemRead]
    delivery_fee_piasters: int
    delivery_address: str | None
    delivery_city: str | None
    delivery_phone: str | None
    shipping_status: ShippingStatus | None
    created_at: datetime
    paid_at: datetime | None


class AdminOrderRead(OrderRead):
    user_id: int


class PayIn(BaseModel):
    payment_method_id: int | None = Field(
        default=None, description="Leave empty to use the default card"
    )


class FakeCardIn(BaseModel):
    """What the player types on the (fake) provider's card page."""

    ref: str
    card_number: str = Field(examples=["4242 4242 4242 4242"])
    exp_month: int = Field(examples=[12])
    exp_year: int = Field(examples=[2030])
    cvc: str = Field(examples=["123"])
