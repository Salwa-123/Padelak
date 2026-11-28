from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, UploadFile, status

from app.deps import CurrentUser, DbSession, require_roles
from app.models.payment import ShippingStatus
from app.models.shop import ProductCategory
from app.models.user import Role
from app.payments.base import PaymentProvider
from app.payments.provider import get_provider
from app.schemas.payment import AdminOrderRead, OrderRead
from app.schemas.shop import (
    Cart,
    CartQuantity,
    DeliveryIn,
    ProductAdmin,
    ProductCard,
    ProductCreate,
    ProductDetail,
    ProductUpdate,
    ShippingUpdate,
    VariantIn,
    VariantUpdate,
)
from app.services import shop
from app.services.shop import Sort

# ---------- public: browse ----------

catalog = APIRouter(prefix="/shop", tags=["shop"])


@catalog.get("/products", response_model=list[ProductCard])
def browse(
    db: DbSession,
    category: ProductCategory | None = None,
    q: Annotated[str | None, Query(max_length=60, description="Search name or brand")] = None,
    sort: Sort = "newest",
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    """The shop grid. Filter with category=rackets|wear|shoes."""
    return shop.list_products(db, category, q, sort, limit, offset)


@catalog.get("/products/{product_id}", response_model=ProductDetail)
def product_page(product_id: int, db: DbSession):
    return shop.get_public_product(db, product_id)


# ---------- player: cart ----------

cart = APIRouter(prefix="/cart", tags=["cart"])


@cart.get("", response_model=Cart)
def my_cart(user: CurrentUser, db: DbSession):
    return shop.get_cart(db, user)


@cart.put("/items/{variant_id}", response_model=Cart)
def set_quantity(variant_id: int, data: CartQuantity, user: CurrentUser, db: DbSession):
    """Add to cart / change quantity. `variant_id` is the size (or "Standard") picked."""
    return shop.set_cart_quantity(db, user, variant_id, data.quantity)


@cart.delete("/items/{variant_id}", response_model=Cart)
def remove(variant_id: int, user: CurrentUser, db: DbSession):
    return shop.remove_from_cart(db, user, variant_id)


@cart.post("/checkout", response_model=OrderRead, status_code=status.HTTP_201_CREATED)
def checkout_cart(data: DeliveryIn, user: CurrentUser, db: DbSession):
    """Creates the order (items + delivery fee). Then pay with POST /orders/{id}/pay.
    The cart is emptied once payment succeeds."""
    return shop.checkout_cart(db, user, data)


# ---------- admin ----------

admin = APIRouter(
    prefix="/admin/shop",
    tags=["admin: shop"],
    dependencies=[Depends(require_roles(Role.admin))],
)


@admin.get("/products", response_model=list[ProductAdmin])
def admin_products(db: DbSession):
    return shop.admin_list(db)


@admin.post("/products", response_model=ProductAdmin, status_code=status.HTTP_201_CREATED)
def create_product(data: ProductCreate, db: DbSession):
    return shop.create_product(db, data)


@admin.patch("/products/{product_id}", response_model=ProductAdmin)
def update_product(product_id: int, data: ProductUpdate, db: DbSession):
    return shop.update_product(db, shop.admin_get(db, product_id), data)


@admin.post("/products/{product_id}/variants", response_model=ProductAdmin, status_code=status.HTTP_201_CREATED)
def add_variant(product_id: int, data: VariantIn, db: DbSession):
    return shop.add_variant(db, shop.admin_get(db, product_id), data)


@admin.patch("/variants/{variant_id}", response_model=ProductAdmin)
def update_variant(variant_id: int, data: VariantUpdate, db: DbSession):
    """Change stock, rename a size, or hide it."""
    return shop.update_variant(db, variant_id, data)


@admin.post("/products/{product_id}/images", response_model=ProductAdmin, status_code=status.HTTP_201_CREATED)
def add_image(product_id: int, file: UploadFile, db: DbSession):
    return shop.add_image(db, shop.admin_get(db, product_id), file)


@admin.delete("/images/{image_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_image(image_id: int, db: DbSession):
    shop.delete_image(db, image_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@admin.get("/orders", response_model=list[AdminOrderRead])
def shop_orders(db: DbSession, shipping_status: ShippingStatus | None = None):
    """Orders to pack and send: use shipping_status=to_ship."""
    return shop.list_shop_orders(db, shipping_status)


@admin.post("/orders/{order_id}/shipping", response_model=AdminOrderRead)
def update_shipping(order_id: int, data: ShippingUpdate, db: DbSession):
    """to_ship -> shipped -> delivered."""
    return shop.set_shipping(db, order_id, data.status)


@admin.post("/orders/{order_id}/cancel", response_model=AdminOrderRead)
def cancel_order(
    order_id: int, db: DbSession, provider: Annotated[PaymentProvider, Depends(get_provider)]
):
    """Cancel a paid order before it ships: full refund (with delivery fee) and items back in stock."""
    return shop.cancel_shop_order(db, order_id, provider)
