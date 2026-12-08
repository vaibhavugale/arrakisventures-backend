from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from enum import Enum
import json
from typing import Annotated, Any
import uuid

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    field_validator,
    model_validator,
)

from app.enums.marketplace import (
    AuctionStatus,
    EmbeddingStatus,
    ListingType,
    ProductStatus,
)

PositiveMoney = Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=2)]


class ProductSortBy(str, Enum):
    """Supported sort orders for product listings."""

    NEWEST = "newest"
    PRICE = "price"
    PRICE_ASC = "price_asc"
    PRICE_DESC = "price_desc"
    ENDING_SOON = "ending_soon"


def validate_auction_window_and_stock(
    *,
    listing_type: ListingType,
    stock: int,
    auction_start_time: datetime | None,
    auction_end_time: datetime | None,
    enforce_active_stock_one: bool = True,
) -> None:
    """Validate auction start/end times and strict stock==1 rule for auction listings."""
    if listing_type == ListingType.FIXED_PRICE:
        if auction_start_time is not None or auction_end_time is not None:
            raise ValueError(
                "auction_start_time and auction_end_time must not be set for FIXED_PRICE listings."
            )
        return

    if auction_start_time is None or auction_end_time is None:
        raise ValueError(
            f"auction_start_time and auction_end_time are required for {listing_type.value} listings."
        )
    if auction_end_time <= auction_start_time:
        raise ValueError("auction_end_time must be after auction_start_time.")
    if enforce_active_stock_one and stock != 1:
        raise ValueError(
            f"stock must be strictly 1 for {listing_type.value} listings."
        )


def _strip_non_empty(value: str, field_name: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} cannot be empty or whitespace.")
    return cleaned


def _validate_json_dict(value: dict[str, Any]) -> dict[str, Any]:
    try:
        json.dumps(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("specifications must be valid JSON.") from exc
    return value


def _validate_images_list(images: Sequence["ProductImageCreate | ProductImageUpdate"]) -> None:
    primary_count = sum(1 for img in images if img.is_primary)
    if primary_count > 1:
        raise ValueError("At most one product image can be marked as primary.")

    image_ids = [
        img.id
        for img in images
        if isinstance(img, ProductImageUpdate) and img.id is not None
    ]
    if len(image_ids) != len(set(image_ids)):
        raise ValueError("Duplicate image ids are not allowed in images.")


def validate_listing_pricing(
    *,
    listing_type: ListingType,
    price: Decimal | None,
    starting_price: Decimal | None,
    buy_now_price: Decimal | None,
    min_bid_increment: Decimal | None,
) -> None:
    """Validate listing-type-specific pricing fields and cross-field relationships."""
    monetary_fields = {
        "price": price,
        "starting_price": starting_price,
        "buy_now_price": buy_now_price,
        "min_bid_increment": min_bid_increment,
    }
    for name, amount in monetary_fields.items():
        if amount is not None and amount <= Decimal("0"):
            raise ValueError(f"{name} must be greater than zero.")

    if listing_type == ListingType.FIXED_PRICE:
        if price is None:
            raise ValueError("price is required for FIXED_PRICE listings.")
        disallowed = [
            name
            for name in ("starting_price", "buy_now_price", "min_bid_increment")
            if monetary_fields[name] is not None
        ]
        if disallowed:
            raise ValueError(
                f"{', '.join(disallowed)} must not be set for FIXED_PRICE listings."
            )
        return

    if price is not None:
        raise ValueError(f"price must not be set for {listing_type.value} listings.")

    if starting_price is None:
        raise ValueError(f"starting_price is required for {listing_type.value} listings.")
    if min_bid_increment is None:
        raise ValueError(f"min_bid_increment is required for {listing_type.value} listings.")

    if listing_type == ListingType.AUCTION:
        if buy_now_price is not None:
            raise ValueError("buy_now_price must not be set for AUCTION listings.")
        return

    if listing_type == ListingType.AUCTION_WITH_BUY_NOW:
        if buy_now_price is None:
            raise ValueError("buy_now_price is required for AUCTION_WITH_BUY_NOW listings.")
        if buy_now_price <= starting_price:
            raise ValueError("buy_now_price must be greater than starting_price.")


class ProductImageBase(BaseModel):
    """Shared fields for product image payloads."""

    model_config = ConfigDict(extra="forbid")

    image_url: HttpUrl
    display_order: int = Field(default=0, ge=0)
    is_primary: bool = False


class ProductImageCreate(ProductImageBase):
    """Schema for creating a product image."""


class ProductImageUpdate(ProductImageBase):
    """Schema for creating or updating a product image during product update."""

    id: uuid.UUID | None = None


class ProductImageMetadataUpdate(BaseModel):
    """Schema for updating product image metadata without replacing the file."""

    model_config = ConfigDict(extra="forbid")

    display_order: int | None = Field(default=None, ge=0)
    is_primary: bool | None = None

    @model_validator(mode="after")
    def validate_non_nullable_and_non_empty(self) -> "ProductImageMetadataUpdate":
        if not self.model_fields_set:
            raise ValueError("At least one field (display_order or is_primary) must be provided.")
        for field_name in ("display_order", "is_primary"):
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"{field_name} cannot be null.")
        return self


class ProductImageDeleteResponse(BaseModel):
    """Response schema returned after deleting a product image."""

    message: str
    id: uuid.UUID
    product_id: uuid.UUID | None


class ProductImageResponse(BaseModel):
    """Response schema representing a stored product image."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    product_id: uuid.UUID | None
    image_url: str
    display_order: int
    is_primary: bool
    created_at: datetime


class ProductCreate(BaseModel):
    """Request schema for creating a new product."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1)
    category_id: uuid.UUID
    listing_type: ListingType
    price: PositiveMoney | None = None
    starting_price: PositiveMoney | None = None
    buy_now_price: PositiveMoney | None = None
    min_bid_increment: PositiveMoney | None = None
    auction_start_time: datetime | None = None
    auction_end_time: datetime | None = None
    stock: int = Field(default=0, ge=0)
    specifications: dict[str, Any] = Field(default_factory=dict)
    images: list[ProductImageCreate] = Field(default_factory=list)
    image_ids: list[uuid.UUID] = Field(default_factory=list)

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str) -> str:
        return _strip_non_empty(value, "title")

    @field_validator("description")
    @classmethod
    def validate_description(cls, value: str) -> str:
        return _strip_non_empty(value, "description")

    @field_validator("specifications")
    @classmethod
    def validate_specifications(cls, value: dict[str, Any]) -> dict[str, Any]:
        return _validate_json_dict(value)

    @field_validator("images")
    @classmethod
    def validate_images(cls, value: list[ProductImageCreate]) -> list[ProductImageCreate]:
        _validate_images_list(value)
        return value

    @field_validator("image_ids")
    @classmethod
    def validate_image_ids(cls, value: list[uuid.UUID]) -> list[uuid.UUID]:
        if len(value) != len(set(value)):
            raise ValueError("Duplicate image_ids are not allowed.")
        return value

    @model_validator(mode="after")
    def validate_pricing_rules(self) -> "ProductCreate":
        if self.images and self.image_ids:
            raise ValueError("Provide either images or image_ids, not both.")
        if (
            self.listing_type in (ListingType.AUCTION, ListingType.AUCTION_WITH_BUY_NOW)
            and "stock" not in self.model_fields_set
        ):
            self.stock = 1

        validate_listing_pricing(
            listing_type=self.listing_type,
            price=self.price,
            starting_price=self.starting_price,
            buy_now_price=self.buy_now_price,
            min_bid_increment=self.min_bid_increment,
        )
        validate_auction_window_and_stock(
            listing_type=self.listing_type,
            stock=self.stock,
            auction_start_time=self.auction_start_time,
            auction_end_time=self.auction_end_time,
        )
        return self


class ProductUpdate(BaseModel):
    """Request schema for updating an existing product."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, min_length=1)
    category_id: uuid.UUID | None = None
    listing_type: ListingType | None = None
    price: PositiveMoney | None = None
    starting_price: PositiveMoney | None = None
    buy_now_price: PositiveMoney | None = None
    min_bid_increment: PositiveMoney | None = None
    auction_start_time: datetime | None = None
    auction_end_time: datetime | None = None
    stock: int | None = Field(default=None, ge=0)
    specifications: dict[str, Any] | None = None
    status: ProductStatus | None = None
    images: list[ProductImageUpdate] | None = None
    image_ids: list[uuid.UUID] | None = None

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _strip_non_empty(value, "title")

    @field_validator("description")
    @classmethod
    def validate_description(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _strip_non_empty(value, "description")

    @field_validator("specifications")
    @classmethod
    def validate_specifications(
        cls, value: dict[str, Any] | None
    ) -> dict[str, Any] | None:
        if value is None:
            return None
        return _validate_json_dict(value)

    @field_validator("images")
    @classmethod
    def validate_images(
        cls, value: list[ProductImageUpdate] | None
    ) -> list[ProductImageUpdate] | None:
        if value is not None:
            _validate_images_list(value)
        return value

    @field_validator("image_ids")
    @classmethod
    def validate_image_ids(
        cls, value: list[uuid.UUID] | None
    ) -> list[uuid.UUID] | None:
        if value is not None and len(value) != len(set(value)):
            raise ValueError("Duplicate image_ids are not allowed.")
        return value

    @model_validator(mode="after")
    def validate_non_nullable_updates(self) -> "ProductUpdate":
        non_nullable_fields = (
            "title",
            "description",
            "category_id",
            "listing_type",
            "stock",
            "specifications",
            "status",
            "images",
            "image_ids",
        )
        for field_name in non_nullable_fields:
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"{field_name} cannot be null.")
        if self.images is not None and self.image_ids is not None:
            raise ValueError("Provide either images or image_ids, not both.")
        return self


class ProductResponse(BaseModel):
    """Response schema representing a product and its associated images."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    seller_id: uuid.UUID
    category_id: uuid.UUID
    title: str
    description: str
    listing_type: ListingType
    price: Decimal | None
    starting_price: Decimal | None
    buy_now_price: Decimal | None
    min_bid_increment: Decimal | None
    auction_start_time: datetime | None
    auction_end_time: datetime | None
    auction_status: AuctionStatus | None
    highest_bid: Decimal | None
    highest_bidder_id: uuid.UUID | None
    winner_id: uuid.UUID | None
    is_paid: bool
    stock: int
    specifications: dict[str, Any]
    status: ProductStatus
    embedding_status: EmbeddingStatus
    embedding_version: int
    embedding_updated_at: datetime | None
    is_deleted: bool
    images: list[ProductImageResponse]
    created_at: datetime
    updated_at: datetime

    @model_validator(mode="after")
    def sort_images(self) -> "ProductResponse":
        self.images = sorted(
            self.images,
            key=lambda img: (img.display_order, img.created_at),
        )
        return self


class ProductListResponse(BaseModel):
    """Paginated response wrapper for product listings."""

    items: list[ProductResponse]
    total: int
    page: int
    page_size: int
    total_pages: int


class ProductDeleteResponse(BaseModel):
    """Response schema returned after soft-deleting a product."""

    message: str
    id: uuid.UUID
    is_deleted: bool

