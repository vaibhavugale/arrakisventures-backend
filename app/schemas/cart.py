from decimal import Decimal
import uuid

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from app.enums.marketplace import ListingType


class CartItemAddRequest(BaseModel):
    """Request schema to add a product to the buyer's cart."""

    model_config = ConfigDict(extra="forbid")

    product_id: uuid.UUID
    quantity: StrictInt = Field(default=1, gt=0)


class CartItemUpdateRequest(BaseModel):
    """Request schema to update cart item quantity (<= 0 removes the item)."""

    model_config = ConfigDict(extra="forbid")

    quantity: StrictInt


class CartItemResponse(BaseModel):
    """Enriched cart item with live product details."""

    id: uuid.UUID
    product_id: uuid.UUID
    title: str
    primary_image_url: str | None
    unit_price: Decimal
    quantity: int
    line_total: Decimal
    available_stock: int
    listing_type: ListingType


class CartResponse(BaseModel):
    """Buyer's shopping cart summary."""

    items: list[CartItemResponse]
    subtotal: Decimal
    total_items: int

