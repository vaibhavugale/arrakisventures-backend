from datetime import datetime
from typing import TYPE_CHECKING
import uuid

from sqlalchemy import Column, DateTime, String, Text, func
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlmodel import Field, Relationship, SQLModel

from app.models.base import utc_now

if TYPE_CHECKING:
    from app.models.product import Product


class Category(SQLModel, table=True):
    """Product catalogue category."""

    __tablename__ = "categories"

    id: uuid.UUID = Field(
        default_factory=uuid.uuid4,
        sa_column=Column(
            PG_UUID(as_uuid=True),
            primary_key=True,
            nullable=False,
        ),
    )
    name: str = Field(
        max_length=100,
        sa_column=Column(String(100), unique=True, nullable=False),
    )
    slug: str = Field(
        max_length=120,
        sa_column=Column(String(120), unique=True, index=True, nullable=False),
    )
    description: str | None = Field(
        default=None,
        sa_column=Column(Text, nullable=True),
    )
    created_at: datetime = Field(
        default_factory=utc_now,
        sa_column=Column(
            DateTime(timezone=True),
            nullable=False,
            server_default=func.now(),
        ),
    )

    products: list["Product"] = Relationship(back_populates="category")

