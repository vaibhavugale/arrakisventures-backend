from datetime import datetime
from typing import TYPE_CHECKING
import uuid

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlmodel import Field, Relationship, SQLModel

from app.core.config import settings
from app.models.base import utc_now

if TYPE_CHECKING:
    from app.models.product import Product


class ProductEmbedding(SQLModel, table=True):
    """Vector embedding chunk for a specific version of a product."""

    __tablename__ = "product_embeddings"
    __table_args__ = (
        UniqueConstraint(
            "product_id",
            "chunk_index",
            "embedding_model",
            "embedding_version",
            name="uq_product_embeddings_product_chunk_model_version",
        ),
        CheckConstraint(
            "chunk_index >= 0",
            name="ck_product_embeddings_chunk_index_non_negative",
        ),
        CheckConstraint(
            "embedding_version >= 1",
            name="ck_product_embeddings_version_positive",
        ),
        Index(
            "ix_product_embeddings_product_version",
            "product_id",
            "embedding_version",
        ),
        Index("ix_product_embeddings_content_hash", "content_hash"),
        Index(
            "ix_product_embeddings_embedding_hnsw",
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
    product_id: uuid.UUID = Field(
        sa_column=Column(
            PG_UUID(as_uuid=True),
            ForeignKey("products.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
    )
    chunk_index: int = Field(
        sa_column=Column(Integer, nullable=False),
    )
    chunk_text: str = Field(
        sa_column=Column(Text, nullable=False),
    )
    embedding: list[float] = Field(
        sa_column=Column(Vector(settings.PRODUCT_EMBEDDING_DIMENSIONS), nullable=False),
    )
    content_hash: str = Field(
        max_length=64,
        sa_column=Column(String(64), nullable=False),
    )
    embedding_model: str = Field(
        max_length=100,
        sa_column=Column(String(100), nullable=False),
    )
    embedding_version: int = Field(
        sa_column=Column(Integer, nullable=False),
    )
    created_at: datetime = Field(
        default_factory=utc_now,
        sa_column=Column(
            DateTime(timezone=True),
            nullable=False,
            server_default=func.now(),
        ),
    )

    product: "Product" = Relationship(back_populates="embeddings")

