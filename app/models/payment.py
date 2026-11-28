import enum
from datetime import datetime

from sqlalchemy import (
    Boolean,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    false,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base, UTCDateTime


class PaymentMethod(Base):
    """A saved card. We only keep the provider's token and what's safe to show."""

    __tablename__ = "payment_methods"
    __table_args__ = (
        UniqueConstraint("provider", "provider_token", name="uq_payment_methods_provider_token"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    provider: Mapped[str] = mapped_column(String(20))
    provider_token: Mapped[str] = mapped_column(String(255))
    brand: Mapped[str] = mapped_column(String(20))
    last4: Mapped[str] = mapped_column(String(4))
    exp_month: Mapped[int] = mapped_column(Integer)
    exp_year: Mapped[int] = mapped_column(Integer)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now())


class OrderStatus(str, enum.Enum):
    pending = "pending"  # waiting for payment
    processing = "processing"  # a charge is in progress
    paid = "paid"
    cancelled = "cancelled"
    refunded = "refunded"
    partially_refunded = "partially_refunded"


class OrderItemKind(str, enum.Enum):
    court_reservation = "court_reservation"  # ref_id = reservation id
    product = "product"  # ref_id = product variant id
    coach_session = "coach_session"  # ref_id = coach session id
    tournament_deposit = "tournament_deposit"  # ref_id = tournament team id
    tournament_balance = "tournament_balance"  # ref_id = tournament team id


class ShippingStatus(str, enum.Enum):
    """Only for orders with shop products."""

    to_ship = "to_ship"
    shipped = "shipped"
    delivered = "delivered"
    cancelled = "cancelled"


class OrderItemStatus(str, enum.Enum):
    active = "active"
    refunded = "refunded"


class Order(Base):
    """One checkout. Courts now; shop products and coach sessions later."""

    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    status: Mapped[OrderStatus] = mapped_column(
        Enum(OrderStatus, native_enum=False, length=20), default=OrderStatus.pending, index=True
    )
    total_piasters: Mapped[int] = mapped_column(Integer)  # items + delivery fee
    currency: Mapped[str] = mapped_column(String(3), default="EGP")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now())
    paid_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    # Delivery (shop orders only)
    delivery_fee_piasters: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    delivery_address: Mapped[str | None] = mapped_column(String(255))
    delivery_city: Mapped[str | None] = mapped_column(String(100))
    delivery_phone: Mapped[str | None] = mapped_column(String(30))
    shipping_status: Mapped[ShippingStatus | None] = mapped_column(
        Enum(ShippingStatus, native_enum=False, length=20), index=True
    )

    items: Mapped[list["OrderItem"]] = relationship(
        back_populates="order", cascade="all, delete-orphan", lazy="selectin", order_by="OrderItem.id"
    )
    payments: Mapped[list["Payment"]] = relationship(
        back_populates="order", lazy="selectin", order_by="Payment.id"
    )


class OrderItem(Base):
    __tablename__ = "order_items"
    __table_args__ = (Index("ix_order_items_kind_ref_id", "kind", "ref_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    kind: Mapped[OrderItemKind] = mapped_column(Enum(OrderItemKind, native_enum=False, length=30))
    ref_id: Mapped[int] = mapped_column(Integer)  # e.g. the reservation id
    description: Mapped[str] = mapped_column(String(255))
    quantity: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    unit_price_piasters: Mapped[int] = mapped_column(Integer)
    amount_piasters: Mapped[int] = mapped_column(Integer)  # unit price x quantity
    # True while stock is set aside for this item (between charging and paid/failed).
    reserved: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    status: Mapped[OrderItemStatus] = mapped_column(
        Enum(OrderItemStatus, native_enum=False, length=20), default=OrderItemStatus.active
    )

    order: Mapped[Order] = relationship(back_populates="items")


class PaymentStatus(str, enum.Enum):
    pending = "pending"
    succeeded = "succeeded"
    failed = "failed"


class Payment(Base):
    """One attempt to charge a card for an order."""

    __tablename__ = "payments"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    payment_method_id: Mapped[int | None] = mapped_column(ForeignKey("payment_methods.id"))
    provider: Mapped[str] = mapped_column(String(20))
    provider_ref: Mapped[str | None] = mapped_column(String(255), index=True)
    amount_piasters: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(3))
    status: Mapped[PaymentStatus] = mapped_column(
        Enum(PaymentStatus, native_enum=False, length=20), default=PaymentStatus.pending
    )
    failure_reason: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now())

    order: Mapped[Order] = relationship(back_populates="payments")
    refunds: Mapped[list["Refund"]] = relationship(back_populates="payment", lazy="selectin")


class Refund(Base):
    __tablename__ = "refunds"

    id: Mapped[int] = mapped_column(primary_key=True)
    payment_id: Mapped[int] = mapped_column(ForeignKey("payments.id"), index=True)
    order_item_id: Mapped[int | None] = mapped_column(ForeignKey("order_items.id"))
    amount_piasters: Mapped[int] = mapped_column(Integer)
    status: Mapped[PaymentStatus] = mapped_column(Enum(PaymentStatus, native_enum=False, length=20))
    provider_ref: Mapped[str | None] = mapped_column(String(255))
    reason: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now())

    payment: Mapped[Payment] = relationship(back_populates="refunds")
