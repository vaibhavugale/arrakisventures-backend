from datetime import datetime
from decimal import Decimal
import uuid

from pydantic import BaseModel, ConfigDict, Field

from app.enums.marketplace import AuctionStatus, OrderStatus, OrderType, PaymentMethod


class CheckoutRequest(BaseModel):
    """Mocked payment checkout request."""

    model_config = ConfigDict(extra="forbid")

    payment_method: PaymentMethod = PaymentMethod.MOCK_CARD
    simulate_failure: bool = False


class OrderItemResponse(BaseModel):
    """Immutable price-snapshotted order line item."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    product_id: uuid.UUID
    product_title: str
    quantity: int
    unit_price: Decimal
    line_total: Decimal
    created_at: datetime


class OrderResponse(BaseModel):
    """Order summary returned after checkout, Pay Now, or in order history."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID
    won_product_id: uuid.UUID | None
    order_type: OrderType
    status: OrderStatus
    payment_method: PaymentMethod
    payment_reference: str
    total_amount: Decimal
    items: list[OrderItemResponse]
    created_at: datetime


class OrderListResponse(BaseModel):
    """Paginated buyer order history."""

    items: list[OrderResponse]
    total: int
    page: int
    page_size: int
    total_pages: int


class PlaceBidRequest(BaseModel):
    """Request schema to place a bid on an active auction product."""

    model_config = ConfigDict(extra="forbid")

    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)


class BidResponse(BaseModel):
    """Bid confirmation response."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    product_id: uuid.UUID
    bidder_id: uuid.UUID
    amount: Decimal
    created_at: datetime


class BidHistoryItemResponse(BaseModel):
    """Public bid history row with masked bidder display name."""

    id: uuid.UUID
    product_id: uuid.UUID
    bidder_name: str
    amount: Decimal
    created_at: datetime


class BidHistoryResponse(BaseModel):
    """Bid history for an auction product."""

    product_id: uuid.UUID
    auction_status: AuctionStatus | None
    highest_bid: Decimal | None
    auction_end_time: datetime | None
    items: list[BidHistoryItemResponse]
