"""Online shop: catalog, cart, cart checkout and (admin) fulfilment."""

from typing import Literal

from fastapi import HTTPException, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.payment import (
    Order,
    OrderItem,
    OrderItemKind,
    OrderItemStatus,
    OrderStatus,
    ShippingStatus,
)
from app.models.shop import CartItem, Product, ProductCategory, ProductImage, ProductVariant
from app.models.user import User
from app.payments.base import PaymentProvider
from app.schemas.shop import (
    Cart,
    CartLine,
    DeliveryIn,
    ProductCard,
    ProductCreate,
    ProductDetail,
    ProductUpdate,
    VariantIn,
    VariantPublic,
    VariantUpdate,
)
from app.services import checkout, storage
from app.services.shop_stock import give_back_stock

Sort = Literal["newest", "price_asc", "price_desc"]


def _not_found(what: str = "Product") -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, f"{what} not found")


def _variant_available(v: ProductVariant) -> bool:
    return v.is_active and v.stock > 0


def _card(p: Product) -> ProductCard:
    return ProductCard(
        id=p.id,
        category=p.category,
        name=p.name,
        brand=p.brand,
        price_piasters=p.price_piasters,
        image_url=p.images[0].url if p.images else None,
        in_stock=any(_variant_available(v) for v in p.variants),
    )


# ---------- public catalog ----------


def list_products(
    db: Session,
    category: ProductCategory | None,
    q: str | None,
    sort: Sort,
    limit: int,
    offset: int,
) -> list[ProductCard]:
    query = select(Product).where(Product.is_active)
    if category:
        query = query.where(Product.category == category)
    if q:
        like = f"%{q.strip().lower()}%"
        query = query.where(
            func.lower(Product.name).like(like) | func.lower(func.coalesce(Product.brand, "")).like(like)
        )
    order = {
        "newest": [Product.id.desc()],
        "price_asc": [Product.price_piasters, Product.id],
        "price_desc": [Product.price_piasters.desc(), Product.id],
    }[sort]
    products = db.scalars(query.order_by(*order).limit(limit).offset(offset))
    return [_card(p) for p in products]


def get_public_product(db: Session, product_id: int) -> ProductDetail:
    p = db.get(Product, product_id)
    if p is None or not p.is_active:
        raise _not_found()
    return ProductDetail(
        **_card(p).model_dump(),
        description=p.description,
        images=p.images,
        variants=[
            VariantPublic(id=v.id, label=v.label, in_stock=_variant_available(v))
            for v in p.variants
            if v.is_active
        ],
    )


# ---------- admin: products ----------


def _commit(db: Session, what: str = "A size with that label already exists") -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, what)


def admin_list(db: Session) -> list[Product]:
    return list(db.scalars(select(Product).order_by(Product.id.desc())))


def admin_get(db: Session, product_id: int) -> Product:
    p = db.get(Product, product_id)
    if p is None:
        raise _not_found()
    return p


def create_product(db: Session, data: ProductCreate) -> Product:
    p = Product(**data.model_dump(exclude={"variants"}))
    p.variants = [ProductVariant(label=v.label.strip(), stock=v.stock) for v in data.variants]
    db.add(p)
    _commit(db)
    db.refresh(p)
    return p


def update_product(db: Session, p: Product, data: ProductUpdate) -> Product:
    for field, value in data.model_dump(exclude_unset=True).items():
        if value is None and field not in ("brand", "description"):
            continue
        setattr(p, field, value)
    db.commit()
    db.refresh(p)
    return p


def add_variant(db: Session, p: Product, data: VariantIn) -> Product:
    p.variants.append(ProductVariant(label=data.label.strip(), stock=data.stock))
    _commit(db)
    db.refresh(p)
    return p


def update_variant(db: Session, variant_id: int, data: VariantUpdate) -> Product:
    v = db.get(ProductVariant, variant_id)
    if v is None:
        raise _not_found("Variant")
    for field, value in data.model_dump(exclude_unset=True).items():
        if value is not None:
            setattr(v, field, value.strip() if field == "label" else value)
    _commit(db)
    db.refresh(v.product)
    return v.product


def add_image(db: Session, p: Product, file: UploadFile) -> Product:
    url = storage.save_upload(
        file,
        folder=f"products/{p.id}",
        allowed_types=storage.IMAGE_TYPES,
        max_bytes=settings.max_page_image_mb * 1024 * 1024,
    )
    next_order = max((i.sort_order for i in p.images), default=-1) + 1
    p.images.append(ProductImage(url=url, sort_order=next_order))
    db.commit()
    db.refresh(p)
    return p


def delete_image(db: Session, image_id: int) -> None:
    img = db.get(ProductImage, image_id)
    if img is None:
        raise _not_found("Image")
    url = img.url
    db.delete(img)
    db.commit()
    storage.delete_media(url)


# ---------- cart ----------


def _cart_rows(db: Session, user: User) -> list[CartItem]:
    return list(
        db.scalars(select(CartItem).where(CartItem.user_id == user.id).order_by(CartItem.id))
    )


def get_cart(db: Session, user: User) -> Cart:
    lines = []
    for row in _cart_rows(db, user):
        v = row.variant
        p = v.product
        lines.append(
            CartLine(
                variant_id=v.id,
                product_id=p.id,
                name=p.name,
                variant_label=v.label,
                image_url=p.images[0].url if p.images else None,
                unit_price_piasters=p.price_piasters,
                quantity=row.quantity,
                line_total_piasters=p.price_piasters * row.quantity,
                available=p.is_active and v.is_active and v.stock >= row.quantity,
            )
        )
    subtotal = sum(line.line_total_piasters for line in lines)
    fee = settings.shop_delivery_fee_piasters if lines else 0
    return Cart(
        items=lines, subtotal_piasters=subtotal, delivery_fee_piasters=fee, total_piasters=subtotal + fee
    )


def set_cart_quantity(db: Session, user: User, variant_id: int, quantity: int) -> Cart:
    v = db.get(ProductVariant, variant_id)
    if v is None or not v.is_active or not v.product.is_active:
        raise _not_found()
    if quantity > settings.max_cart_quantity:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"You can buy at most {settings.max_cart_quantity} of one item",
        )
    if quantity > v.stock:
        detail = "Sold out" if v.stock == 0 else f"Only {v.stock} left"
        raise HTTPException(status.HTTP_409_CONFLICT, detail)
    row = db.scalar(
        select(CartItem).where(CartItem.user_id == user.id, CartItem.variant_id == variant_id)
    )
    if row:
        row.quantity = quantity
    else:
        db.add(CartItem(user_id=user.id, variant_id=variant_id, quantity=quantity))
    _commit(db, "Please try again")
    return get_cart(db, user)


def remove_from_cart(db: Session, user: User, variant_id: int) -> Cart:
    row = db.scalar(
        select(CartItem).where(CartItem.user_id == user.id, CartItem.variant_id == variant_id)
    )
    if row:
        db.delete(row)
        db.commit()
    return get_cart(db, user)


def checkout_cart(db: Session, user: User, delivery: DeliveryIn) -> Order:
    rows = _cart_rows(db, user)
    if not rows:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Your cart is empty")

    order = Order(
        user_id=user.id,
        status=OrderStatus.pending,
        currency=settings.currency,
        delivery_fee_piasters=settings.shop_delivery_fee_piasters,
        delivery_address=delivery.address.strip(),
        delivery_city=delivery.city.strip(),
        delivery_phone=delivery.phone.strip(),
    )
    for row in rows:
        v, p = row.variant, row.variant.product
        if not (p.is_active and v.is_active and v.stock >= row.quantity):
            detail = f"{p.name} ({v.label}) " + ("is sold out" if v.stock == 0 else f"has only {v.stock} left")
            raise HTTPException(status.HTTP_409_CONFLICT, detail)
        name = p.name if v.label.lower() == "standard" else f"{p.name} ({v.label})"
        order.items.append(
            OrderItem(
                kind=OrderItemKind.product,
                ref_id=v.id,
                description=name,
                quantity=row.quantity,
                unit_price_piasters=p.price_piasters,
                amount_piasters=p.price_piasters * row.quantity,
            )
        )
    order.total_piasters = sum(i.amount_piasters for i in order.items) + order.delivery_fee_piasters

    checkout.cancel_unpaid_orders_with(db, user.id, [(OrderItemKind.product, r.variant_id) for r in rows])
    db.add(order)
    db.commit()
    db.refresh(order)
    return order


# ---------- admin: shop orders ----------


def _shop_order(db: Session, order_id: int) -> Order:
    order = db.get(Order, order_id)
    if order is None or order.shipping_status is None:
        raise _not_found("Shop order")
    return order


def list_shop_orders(db: Session, shipping_status: ShippingStatus | None) -> list[Order]:
    q = select(Order).where(Order.shipping_status.is_not(None))
    if shipping_status:
        q = q.where(Order.shipping_status == shipping_status)
    return list(db.scalars(q.order_by(Order.paid_at, Order.id)))


_NEXT = {ShippingStatus.to_ship: ShippingStatus.shipped, ShippingStatus.shipped: ShippingStatus.delivered}


def set_shipping(db: Session, order_id: int, new_status: ShippingStatus) -> Order:
    order = _shop_order(db, order_id)
    if _NEXT.get(order.shipping_status) != new_status:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Can't go from {order.shipping_status.value} to {new_status.value}",
        )
    order.shipping_status = new_status
    db.commit()
    db.refresh(order)
    return order


def cancel_shop_order(db: Session, order_id: int, provider: PaymentProvider) -> Order:
    """Admin: cancel a paid order that hasn't shipped yet. Full refund (incl. delivery) and restock."""
    order = _shop_order(db, order_id)
    if order.shipping_status != ShippingStatus.to_ship or order.status != OrderStatus.paid:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Only paid orders that haven't shipped can be cancelled"
        )
    active = [i for i in order.items if i.status == OrderItemStatus.active]
    for n, item in enumerate(active):
        fee = order.delivery_fee_piasters if n == 0 else 0
        checkout.refund_order_item(db, provider, item, "Cancelled by Padelak", extra_piasters=fee)
        give_back_stock(db, item.ref_id, item.quantity)
    order.shipping_status = ShippingStatus.cancelled
    db.commit()
    db.refresh(order)
    return order
