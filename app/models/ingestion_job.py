from datetime import datetime
from typing import TYPE_CHECKING
import uuid

from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
    Integer,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlmodel import Field, Relationship, SQLModel

from app.enums.marketplace import IngestionOperation, IngestionStatus
from app.models.base import utc_now

if TYPE_CHECKING:
    from app.models.product import Product


class IngestionJob(SQLModel, table=True):
    """Queue entry tracking async embedding ingestion work for a product."""

    __tablename__ = "ingestion_jobs"
    __table_args__ = (
        CheckConstraint(
            "attempts >= 0",
            name="ck_ingestion_jobs_attempts_non_negative",
        ),
        CheckConstraint(
            "max_attempts >= 1",
            name="ck_ingestion_jobs_max_attempts_positive",
        ),
        CheckConstraint(
            "attempts <= max_attempts",
            name="ck_ingestion_jobs_attempts_lte_max_attempts",
        ),
        Index("ix_ingestion_jobs_status", "status"),
        Index("ix_ingestion_jobs_created_at", "created_at"),
        Index("ix_ingestion_jobs_status_created_at", "status", "created_at"),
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
            ForeignKey("products.id", ondelete="RESTRICT"),
            nullable=False,
            index=True,
        ),
    )
    operation: IngestionOperation = Field(
        sa_column=Column(
            SAEnum(IngestionOperation, name="ingestion_operation"),
            nullable=False,
        ),
    )
    status: IngestionStatus = Field(
        default=IngestionStatus.PENDING,
        sa_column=Column(
            SAEnum(IngestionStatus, name="ingestion_status"),
            nullable=False,
            server_default=text("'PENDING'"),
        ),
    )
    attempts: int = Field(
        default=0,
        sa_column=Column(Integer, nullable=False, server_default=text("0")),
    )
    max_attempts: int = Field(
        default=3,
        sa_column=Column(Integer, nullable=False, server_default=text("3")),
    )
    error_message: str | None = Field(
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
    updated_at: datetime = Field(
        default_factory=utc_now,
        sa_column=Column(
            DateTime(timezone=True),
            nullable=False,
            server_default=func.now(),
            onupdate=utc_now,
        ),
    )
    processed_at: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True), nullable=True),
    )

    product: "Product" = Relationship(back_populates="ingestion_jobs")

