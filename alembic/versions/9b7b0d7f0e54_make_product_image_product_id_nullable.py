"""make_product_image_product_id_nullable

Revision ID: 9b7b0d7f0e54
Revises: 7e5ccedd5b6e
Create Date: 2026-12-08 09:46:25.054597

"""
from typing import Sequence, Union

from alembic import op
import pgvector.sqlalchemy
import sqlalchemy as sa
import sqlmodel


# revision identifiers, used by Alembic.
revision: str = '9b7b0d7f0e54'
down_revision: Union[str, Sequence[str], None] = '7e5ccedd5b6e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.alter_column(
        'product_images',
        'product_id',
        existing_type=sa.UUID(),
        nullable=True,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DELETE FROM product_images WHERE product_id IS NULL;")
    op.alter_column(
        'product_images',
        'product_id',
        existing_type=sa.UUID(),
        nullable=False,
    )
