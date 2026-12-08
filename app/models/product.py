from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any
import uuid

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlmodel import Field, Relationship, SQLModel

from app.core.config import settings
from app.enums.marketplace import (
    AuctionStatus,
    EmbeddingStatus,
    ListingType,
    ProductStatus,
)
from app.models.base import utc_now

if TYPE_CHECKING:
    from app.models.bid import Bid
    from app.models.category import Category
    from app.models.ingestion_job import IngestionJob
    from app.models.product_embedding import ProductEmbedding
    from app.models.product_image import ProductImage
    from app.models.user import User


class Product(SQLModel, table=True):
    """Catalogue product supporting fixed-price and auction listing configurations."""

    __tablename__ = "products"
    __table_args__ = (
        CheckConstraint("stock >= 0", name="ck_products_stock_non_negative"),
        CheckConstraint(
            "(price IS NULL OR price > 0) "
            "AND (starting_price IS NULL OR starting_price > 0) "
            "AND (buy_now_price IS NULL OR buy_now_price > 0) "
            "AND (min_bid_increment IS NULL OR min_bid_increment > 0)",
            name="ck_products_prices_positive",
        ),
        CheckConstraint(
            "("
            "listing_type = 'FIXED_PRICE' "
            "AND price IS NOT NULL "
            "AND starting_price IS NULL "
            "AND buy_now_price IS NULL "
            "AND min_bid_increment IS NULL"
            ") OR ("
            "listing_type = 'AUCTION' "
            "AND starting_price IS NOT NULL "
            "AND price IS NULL "
            "AND buy_now_price IS NULL"
            ") OR ("
            "listing_type = 'AUCTION_WITH_BUY_NOW' "
            "AND starting_price IS NOT NULL "
            "AND buy_now_price IS NOT NULL "
            "AND price IS NULL"
            ")",
            name="ck_products_listing_type_pricing",
        ),
        CheckConstraint(
            "(buy_now_price IS NULL OR starting_price IS NULL OR buy_now_price > starting_price)",
            name="ck_products_auction_price_relationships",
        ),
        CheckConstraint(
            "("
            "listing_type = 'FIXED_PRICE' "
            "AND auction_start_time IS NULL "
            "AND auction_end_time IS NULL"
            ") OR ("
            "listing_type IN ('AUCTION', 'AUCTION_WITH_BUY_NOW') "
            "AND auction_start_time IS NOT NULL "
            "AND auction_end_time IS NOT NULL "
            "AND auction_end_time > auction_start_time "
            "AND stock IN (0, 1)"
            ")",
            name="ck_products_auction_window_and_stock",
        ),
        CheckConstraint(
            "embedding_version >= 1",
            name="ck_products_embedding_version_positive",
        ),
        Index("ix_products_status_is_deleted", "status", "is_deleted"),
        Index(
            "ix_products_category_status_deleted",
            "category_id",
            "status",
            "is_deleted",
        ),
        Index("ix_products_listing_type", "listing_type"),
        Index("ix_products_auction_status_end_time", "auction_status", "auction_end_time"),
        Index("ix_products_embedding_status", "embedding_status"),
        Index("ix_products_next_retry_at", "next_retry_at"),
        Index(
            "ix_products_specifications_gin",
            "specifications",
            postgresql_using="gin",
        ),
        Index(
            "ix_products_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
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
    seller_id: uuid.UUID = Field(
        sa_column=Column(
            PG_UUID(as_uuid=True),
            ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
            index=True,
        ),
    )
    category_id: uuid.UUID = Field(
        sa_column=Column(
            PG_UUID(as_uuid=True),
            ForeignKey("categories.id", ondelete="RESTRICT"),
            nullable=False,
            index=True,
        ),
    )
    title: str = Field(
        max_length=200,
        sa_column=Column(String(200), nullable=False),
    )
    description: str = Field(
        sa_column=Column(Text, nullable=False),
    )
    listing_type: ListingType = Field(
        sa_column=Column(
            SAEnum(ListingType, name="listing_type"),
            nullable=False,
        ),
    )
    price: Decimal | None = Field(
        default=None,
        sa_column=Column(Numeric(12, 2), nullable=True),
    )
    starting_price: Decimal | None = Field(
        default=None,
        sa_column=Column(Numeric(12, 2), nullable=True),
    )
    buy_now_price: Decimal | None = Field(
        default=None,
        sa_column=Column(Numeric(12, 2), nullable=True),
    )
    min_bid_increment: Decimal | None = Field(
        default=None,
        sa_column=Column(Numeric(12, 2), nullable=True),
    )
    auction_start_time: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True), nullable=True),
    )
    auction_end_time: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True), nullable=True, index=True),
    )
    auction_status: AuctionStatus | None = Field(
        default=None,
        sa_column=Column(SAEnum(AuctionStatus, name="auction_status"), nullable=True),
    )
    highest_bid: Decimal | None = Field(
        default=None,
        sa_column=Column(Numeric(12, 2), nullable=True),
    )
    highest_bidder_id: uuid.UUID | None = Field(
        default=None,
        sa_column=Column(
            PG_UUID(as_uuid=True),
            ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    winner_id: uuid.UUID | None = Field(
        default=None,
        sa_column=Column(
            PG_UUID(as_uuid=True),
            ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
    )
    is_paid: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, server_default=text("false")),
    )
    stock: int = Field(
        default=0,
        sa_column=Column(Integer, nullable=False, server_default=text("0")),
    )
    specifications: dict[str, Any] = Field(
        default_factory=dict,
        sa_column=Column(
            JSONB,
            nullable=False,
            server_default=text("'{}'::jsonb"),
        ),
    )
    status: ProductStatus = Field(
        default=ProductStatus.DRAFT,
        sa_column=Column(
            SAEnum(ProductStatus, name="product_status"),
            nullable=False,
            server_default=text("'DRAFT'"),
        ),
    )
    embedding_status: EmbeddingStatus = Field(
        default=EmbeddingStatus.PENDING,
        sa_column=Column(
            SAEnum(EmbeddingStatus, name="embedding_status"),
            nullable=False,
            server_default=text("'PENDING'"),
        ),
    )
    embedding_attempts: int = Field(
        default=0,
        sa_column=Column(Integer, nullable=False, server_default=text("0")),
    )
    next_retry_at: datetime | None = Field(
        default_factory=utc_now,
        sa_column=Column(
            DateTime(timezone=True),
            nullable=True,
            server_default=text("now()"),
        ),
    )
    embedding_error: str | None = Field(
        default=None,
        sa_column=Column(Text, nullable=True),
    )
    embedding_version: int = Field(
        default=1,
        sa_column=Column(Integer, nullable=False, server_default=text("1")),
    )
    embedding_updated_at: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True), nullable=True),
    )
    embedding: list[float] | None = Field(
        default=None,
        sa_column=Column(
            Vector(settings.PRODUCT_EMBEDDING_DIMENSIONS),
            nullable=True,
        ),
    )
    is_deleted: bool = Field(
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
    updated_at: datetime = Field(
        default_factory=utc_now,
        sa_column=Column(
            DateTime(timezone=True),
            nullable=False,
            server_default=func.now(),
            onupdate=utc_now,
        ),
    )

    seller: "User" = Relationship(
        back_populates="products",
        sa_relationship_kwargs={"foreign_keys": "[Product.seller_id]"},
    )
    category: "Category" = Relationship(back_populates="products")
    bids: list["Bid"] = Relationship(
        back_populates="product",
        sa_relationship_kwargs={
            "cascade": "all, delete-orphan",
            "passive_deletes": True,
        },
    )
    images: list["ProductImage"] = Relationship(
        back_populates="product",
        sa_relationship_kwargs={
            "cascade": "all, delete-orphan",
            "passive_deletes": True,
        },
    )
    embeddings: list["ProductEmbedding"] = Relationship(
        back_populates="product",
        sa_relationship_kwargs={
            "cascade": "all, delete-orphan",
            "passive_deletes": True,
        },
    )
    ingestion_jobs: list["IngestionJob"] = Relationship(
        back_populates="product",
        sa_relationship_kwargs={"passive_deletes": True},
    )

