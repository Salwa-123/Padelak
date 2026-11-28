from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.payment import ShippingStatus
from app.models.shop import ProductCategory

# ---------- public catalog ----------


class VariantPublic(BaseModel):
    id: int
    label: str
    in_stock: bool


class ImageRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    url: str


class ProductCard(BaseModel):
    """One tile in the shop grid."""

    id: int
    category: ProductCategory
    name: str
    brand: str | None
    price_piasters: int
    image_url: str | None
    in_stock: bool


class ProductDetail(ProductCard):
    description: str | None
    images: list[ImageRead]
    variants: list[VariantPublic]


# ---------- admin ----------


class VariantIn(BaseModel):
    label: str = Field(min_length=1, max_length=30, examples=["42", "M", "Standard"])
    stock: int = Field(ge=0, le=100_000)


class ProductCreate(BaseModel):
    category: ProductCategory
    name: str = Field(min_length=2, max_length=120)
    brand: str | None = Field(default=None, max_length=60)
    description: str | None = Field(default=None, max_length=2000)
    price_piasters: int = Field(gt=0, le=100_000_000, description="100 piasters = 1 EGP")
    variants: list[VariantIn] = Field(
        min_length=1, description='Sizes with stock. Rackets: [{"label": "Standard", "stock": 5}]'
    )

    @field_validator("variants")
    @classmethod
    def unique_labels(cls, v: list[VariantIn]) -> list[VariantIn]:
        labels = [x.label.strip().lower() for x in v]
        if len(set(labels)) != len(labels):
            raise ValueError("Each size/variant label must be different")
        return v


class ProductUpdate(BaseModel):
    category: ProductCategory | None = None
    name: str | None = Field(default=None, min_length=2, max_length=120)
    brand: str | None = Field(default=None, max_length=60)
    description: str | None = Field(default=None, max_length=2000)
    price_piasters: int | None = Field(default=None, gt=0, le=100_000_000)
    is_active: bool | None = None


class VariantUpdate(BaseModel):
    label: str | None = Field(default=None, min_length=1, max_length=30)
    stock: int | None = Field(default=None, ge=0, le=100_000)
    is_active: bool | None = None


class VariantAdmin(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    label: str
    stock: int
    is_active: bool


class ProductAdmin(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    category: ProductCategory
    name: str
    brand: str | None
    description: str | None
    price_piasters: int
    is_active: bool
    images: list[ImageRead]
    variants: list[VariantAdmin]
    created_at: datetime


class ShippingUpdate(BaseModel):
    status: Literal[ShippingStatus.shipped, ShippingStatus.delivered]


# ---------- cart ----------


class CartQuantity(BaseModel):
    quantity: int = Field(ge=1, description="Set the quantity (use DELETE to remove)")


class CartLine(BaseModel):
    variant_id: int
    product_id: int
    name: str
    variant_label: str
    image_url: str | None
    unit_price_piasters: int
    quantity: int
    line_total_piasters: int
    available: bool = Field(description="False if it's sold out or not enough left")


class Cart(BaseModel):
    items: list[CartLine]
    subtotal_piasters: int
    delivery_fee_piasters: int
    total_piasters: int


class DeliveryIn(BaseModel):
    address: str = Field(min_length=5, max_length=255)
    city: str = Field(min_length=2, max_length=100)
    phone: str = Field(pattern=r"^\+?[0-9 ]{8,20}$", examples=["+20 100 123 4567"])
