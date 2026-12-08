"""add_product_embedding_vector_768

Revision ID: c0189141dbf4
Revises: 9b7b0d7f0e54
Create Date: 2026-12-08 11:16:27.257821

"""
from typing import Sequence, Union

from alembic import op
import pgvector.sqlalchemy
import sqlalchemy as sa
import sqlmodel

from app.core.config import settings


# revision identifiers, used by Alembic.
revision: str = 'c0189141dbf4'
down_revision: Union[str, Sequence[str], None] = '9b7b0d7f0e54'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute("CREATE EXTENSION IF NOT EXISTS vector;")
    op.add_column(
        "products",
        sa.Column(
            "embedding",
            pgvector.sqlalchemy.Vector(settings.PRODUCT_EMBEDDING_DIMENSIONS),
            nullable=True,
        ),
    )
    op.create_index(
        "ix_products_embedding_hnsw",
        "products",
        ["embedding"],
        unique=False,
        postgresql_using="hnsw",
        postgresql_with={"m": 16, "ef_construction": 64},
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(
        "ix_products_embedding_hnsw",
        table_name="products",
        postgresql_using="hnsw",
        postgresql_with={"m": 16, "ef_construction": 64},
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )
    op.drop_column("products", "embedding")
