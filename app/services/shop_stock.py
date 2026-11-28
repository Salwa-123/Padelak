"""How shop products behave inside checkout (stock is taken when paying, given back on failure)."""

from datetime import datetime

from fastapi import HTTPException, status
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.models.payment import OrderItem, ShippingStatus
from app.models.shop import CartItem, Product, ProductVariant


def take_stock(db: Session, variant_id: int, quantity: int) -> bool:
    """Atomically removes `quantity` from stock. False if there isn't enough.
    A single UPDATE ... WHERE stock >= n, so two buyers can never both get the last one."""
    on_sale = select(Product.id).where(Product.id == ProductVariant.product_id, Product.is_active)
    result = db.execute(
        update(ProductVariant)
        .where(
            ProductVariant.id == variant_id,
            ProductVariant.is_active,
            ProductVariant.stock >= quantity,
            on_sale.exists(),
        )
        .values(stock=ProductVariant.stock - quantity)
        .execution_options(synchronize_session=False)
    )
    return result.rowcount == 1


def give_back_stock(db: Session, variant_id: int, quantity: int) -> None:
    db.execute(
        update(ProductVariant)
        .where(ProductVariant.id == variant_id)
        .values(stock=ProductVariant.stock + quantity)
        .execution_options(synchronize_session=False)
    )


class ProductItem:
    def ensure_payable(self, db: Session, item: OrderItem, now: datetime) -> None:
        if item.reserved:
            return
        if not take_stock(db, item.ref_id, item.quantity):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"Sorry, {item.description} is out of stock (or not enough left)",
            )
        item.reserved = True

    def release(self, db: Session, item: OrderItem, now: datetime) -> None:
        if item.reserved:
            give_back_stock(db, item.ref_id, item.quantity)
            item.reserved = False

    def can_confirm(self, db: Session, item: OrderItem, now: datetime) -> bool:
        if not item.reserved:  # e.g. a late payment after stock was given back
            item.reserved = take_stock(db, item.ref_id, item.quantity)
        return item.reserved

    def confirm(self, db: Session, item: OrderItem, now: datetime) -> None:
        item.reserved = False  # the stock is now sold, not just set aside
        order = item.order
        order.shipping_status = ShippingStatus.to_ship
        db.execute(
            delete(CartItem).where(
                CartItem.user_id == order.user_id, CartItem.variant_id == item.ref_id
            )
        )
