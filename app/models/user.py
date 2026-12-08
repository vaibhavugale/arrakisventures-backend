from datetime import datetime
from typing import TYPE_CHECKING
import uuid

from sqlalchemy import Boolean, Column, DateTime, Enum as SAEnum, String, func, text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlmodel import Field, Relationship, SQLModel

from app.enums.marketplace import UserRole
from app.models.base import utc_now

if TYPE_CHECKING:
    from app.models.product import Product


class User(SQLModel, table=True):
    """Marketplace user account (buyer or administrator)."""

    __tablename__ = "users"

    id: uuid.UUID = Field(
        default_factory=uuid.uuid4,
        sa_column=Column(
            PG_UUID(as_uuid=True),
            primary_key=True,
            nullable=False,
        ),
    )
    name: str = Field(
        max_length=150,
        sa_column=Column(String(150), nullable=False),
    )
    email: str = Field(
        max_length=255,
        sa_column=Column(String(255), unique=True, index=True, nullable=False),
    )
    password_hash: str = Field(
        sa_column=Column(String, nullable=False),
    )
    role: UserRole = Field(
        default=UserRole.BUYER,
        sa_column=Column(
            SAEnum(UserRole, name="user_role"),
            nullable=False,
            server_default=text("'BUYER'"),
        ),
    )
    is_active: bool = Field(
        default=True,
        sa_column=Column(Boolean, nullable=False, server_default=text("true")),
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

    products: list["Product"] = Relationship(
        back_populates="seller",
        sa_relationship_kwargs={"foreign_keys": "[Product.seller_id]"},
    )

