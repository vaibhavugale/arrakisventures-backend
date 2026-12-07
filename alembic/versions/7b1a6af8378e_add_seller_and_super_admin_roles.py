"""add_seller_and_super_admin_roles

Revision ID: 7b1a6af8378e
Revises: 3797d663230c
Create Date: 2026-12-07 21:53:16.704714

"""
from typing import Sequence, Union

from alembic import op
import pgvector.sqlalchemy
import sqlalchemy as sa
import sqlmodel


# revision identifiers, used by Alembic.
revision: str = '7b1a6af8378e'
down_revision: Union[str, Sequence[str], None] = '3797d663230c'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute("ALTER TYPE user_role RENAME VALUE 'ADMIN' TO 'SUPER_ADMIN';")
    op.execute("ALTER TYPE user_role ADD VALUE IF NOT EXISTS 'SELLER';")


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("UPDATE users SET role = 'BUYER' WHERE role = 'SELLER';")
    op.execute("ALTER TYPE user_role RENAME VALUE 'SUPER_ADMIN' TO 'ADMIN';")
