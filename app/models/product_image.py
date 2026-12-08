from datetime import datetime
from typing import TYPE_CHECKING, Optional
import uuid

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlmodel import Field, Relationship, SQLModel

from app.models.base import utc_now

if TYPE_CHECKING:
    from app.models.product import Product


class ProductImage(SQLModel, table=True):
    """Ordered image gallery entry belonging to a product."""

    __tablename__ = "product_images"
    __table_args__ = (
        CheckConstraint(
            "display_order >= 0",
            name="ck_product_images_display_order_non_negative",
        ),
        Index("ix_product_images_product_order", "product_id", "display_order"),
        Index(
            "uq_product_images_one_primary_per_product",
            "product_id",
            unique=True,
            postgresql_where=text("is_primary IS TRUE"),
        ),
    )

    id: uuid.UUID = Field(
        default_factory=uuid.uuid4,
        sa_column=Column(
            PG_UUID(as_uuid=True),
            primary_key=True,
            nullable=False,
        ),
    )
    product_id: uuid.UUID | None = Field(
        default=None,
        sa_column=Column(
            PG_UUID(as_uuid=True),
            ForeignKey("products.id", ondelete="CASCADE"),
            nullable=True,
            index=True,
        ),
    )
    image_url: str = Field(
        sa_column=Column(Text, nullable=False),
    )
    display_order: int = Field(
        default=0,
        sa_column=Column(Integer, nullable=False, server_default=text("0")),
    )
    is_primary: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, server_default=text("false")),
    )
    created_at: datetime = Field(
        default_factory=utc_now,
        sa_column=Column(
            DateTime(timezone=True),
            nullable=False,
            server_default=func.now(),
        ),
    )

    product: Optional["Product"] = Relationship(back_populates="images")

