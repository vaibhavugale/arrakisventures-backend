from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING
import uuid

from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
    Numeric,
    String,
    func,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlmodel import Field, Relationship, SQLModel

from app.enums.marketplace import OrderStatus, OrderType, PaymentMethod
from app.models.base import utc_now

if TYPE_CHECKING:
    from app.models.order_item import OrderItem


class Order(SQLModel, table=True):
    """Completed marketplace order created via cart checkout, Buy Now, or auction win."""

    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint("total_amount > 0", name="ck_orders_total_amount_positive"),
        Index("ix_orders_user_created", "user_id", "created_at"),
    )

    id: uuid.UUID = Field(
        default_factory=uuid.uuid4,
        sa_column=Column(PG_UUID(as_uuid=True), primary_key=True, nullable=False),
    )
    user_id: uuid.UUID = Field(
        sa_column=Column(
            PG_UUID(as_uuid=True),
            ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
            index=True,
        ),
    )
    won_product_id: uuid.UUID | None = Field(
        default=None,
        sa_column=Column(
            PG_UUID(as_uuid=True),
            ForeignKey("products.id", ondelete="RESTRICT"),
            nullable=True,
            unique=True,
        ),
    )
    order_type: OrderType = Field(
        sa_column=Column(SAEnum(OrderType, name="order_type"), nullable=False),
    )
    status: OrderStatus = Field(
        default=OrderStatus.PAID,
        sa_column=Column(SAEnum(OrderStatus, name="order_status"), nullable=False),
    )
    payment_method: PaymentMethod = Field(
        sa_column=Column(SAEnum(PaymentMethod, name="payment_method"), nullable=False),
    )
    payment_reference: str = Field(
        max_length=100,
        sa_column=Column(String(100), unique=True, nullable=False),
    )
    total_amount: Decimal = Field(
        sa_column=Column(Numeric(12, 2), nullable=False),
    )
    created_at: datetime = Field(
        default_factory=utc_now,
        sa_column=Column(
            DateTime(timezone=True), nullable=False, server_default=func.now()
        ),
    )

    items: list["OrderItem"] = Relationship(
        back_populates="order",
        sa_relationship_kwargs={"cascade": "all, delete-orphan", "passive_deletes": True},
    )

