"""drop_reserve_price_from_products

Revision ID: 7e5ccedd5b6e
Revises: 7b1a6af8378e
Create Date: 2026-12-07 23:08:50.046111

"""
from typing import Sequence, Union

from alembic import op
import pgvector.sqlalchemy
import sqlalchemy as sa
import sqlmodel


# revision identifiers, used by Alembic.
revision: str = '7e5ccedd5b6e'
down_revision: Union[str, Sequence[str], None] = '7b1a6af8378e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.drop_constraint('ck_products_auction_price_relationships', 'products', type_='check')
    op.drop_constraint('ck_products_listing_type_pricing', 'products', type_='check')
    op.drop_constraint('ck_products_prices_positive', 'products', type_='check')
    op.drop_column('products', 'reserve_price')
    op.create_check_constraint(
        'ck_products_prices_positive',
        'products',
        '(price IS NULL OR price > 0) '
        'AND (starting_price IS NULL OR starting_price > 0) '
        'AND (buy_now_price IS NULL OR buy_now_price > 0) '
        'AND (min_bid_increment IS NULL OR min_bid_increment > 0)',
    )
    op.create_check_constraint(
        'ck_products_listing_type_pricing',
        'products',
        "(listing_type = 'FIXED_PRICE' AND price IS NOT NULL AND starting_price IS NULL AND buy_now_price IS NULL AND min_bid_increment IS NULL) "
        "OR (listing_type = 'AUCTION' AND starting_price IS NOT NULL AND price IS NULL AND buy_now_price IS NULL) "
        "OR (listing_type = 'AUCTION_WITH_BUY_NOW' AND starting_price IS NOT NULL AND buy_now_price IS NOT NULL AND price IS NULL)",
    )
    op.create_check_constraint(
        'ck_products_auction_price_relationships',
        'products',
        '(buy_now_price IS NULL OR starting_price IS NULL OR buy_now_price > starting_price)',
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint('ck_products_auction_price_relationships', 'products', type_='check')
    op.drop_constraint('ck_products_listing_type_pricing', 'products', type_='check')
    op.drop_constraint('ck_products_prices_positive', 'products', type_='check')
    op.add_column(
        'products',
        sa.Column('reserve_price', sa.Numeric(precision=12, scale=2), nullable=True),
    )
    op.create_check_constraint(
        'ck_products_prices_positive',
        'products',
        '(price IS NULL OR price > 0) '
        'AND (starting_price IS NULL OR starting_price > 0) '
        'AND (reserve_price IS NULL OR reserve_price > 0) '
        'AND (buy_now_price IS NULL OR buy_now_price > 0) '
        'AND (min_bid_increment IS NULL OR min_bid_increment > 0)',
    )
    op.create_check_constraint(
        'ck_products_listing_type_pricing',
        'products',
        "(listing_type = 'FIXED_PRICE' AND price IS NOT NULL AND starting_price IS NULL AND reserve_price IS NULL AND buy_now_price IS NULL AND min_bid_increment IS NULL) "
        "OR (listing_type = 'AUCTION' AND starting_price IS NOT NULL AND price IS NULL AND buy_now_price IS NULL) "
        "OR (listing_type = 'AUCTION_WITH_BUY_NOW' AND starting_price IS NOT NULL AND buy_now_price IS NOT NULL AND price IS NULL)",
    )
    op.create_check_constraint(
        'ck_products_auction_price_relationships',
        'products',
        '(reserve_price IS NULL OR starting_price IS NULL OR reserve_price >= starting_price) '
        'AND (buy_now_price IS NULL OR starting_price IS NULL OR buy_now_price > starting_price) '
        'AND (buy_now_price IS NULL OR reserve_price IS NULL OR buy_now_price >= reserve_price)',
    )
