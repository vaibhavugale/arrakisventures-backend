"""merge_auction_into_product

Revision ID: 441892479c72
Revises: e81e62554bf4
Create Date: 2026-12-08 14:57:58.869538

"""
from typing import Sequence, Union

from alembic import op
import pgvector.sqlalchemy
import sqlalchemy as sa
import sqlmodel
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = '441892479c72'
down_revision: Union[str, Sequence[str], None] = 'e81e62554bf4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema: move auction fields onto products and drop auctions table."""
    op.add_column(
        "products",
        sa.Column("auction_start_time", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "products",
        sa.Column("auction_end_time", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "products",
        sa.Column(
            "auction_status",
            postgresql.ENUM(
                "ACTIVE",
                "SOLD",
                "BOUGHT_NOW",
                "NO_SALE",
                "CANCELLED",
                name="auction_status",
                create_type=False,
            ),
            nullable=True,
        ),
    )
    op.add_column(
        "products",
        sa.Column("highest_bid", sa.Numeric(precision=12, scale=2), nullable=True),
    )
    op.add_column(
        "products",
        sa.Column("highest_bidder_id", sa.UUID(), nullable=True),
    )
    op.add_column(
        "products",
        sa.Column("winner_id", sa.UUID(), nullable=True),
    )
    op.add_column(
        "products",
        sa.Column("is_paid", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.create_foreign_key(
        "products_highest_bidder_id_fkey",
        "products",
        "users",
        ["highest_bidder_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "products_winner_id_fkey",
        "products",
        "users",
        ["winner_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(op.f("ix_products_auction_end_time"), "products", ["auction_end_time"], unique=False)
    op.create_index(
        "ix_products_auction_status_end_time",
        "products",
        ["auction_status", "auction_end_time"],
        unique=False,
    )
    op.create_index(op.f("ix_products_winner_id"), "products", ["winner_id"], unique=False)

    # Backfill existing seeded auction products so the new check constraint passes cleanly.
    op.execute(
        "UPDATE products "
        "SET auction_start_time = now(), "
        "    auction_end_time = now() + interval '7 days', "
        "    auction_status = 'ACTIVE', "
        "    stock = 1 "
        "WHERE listing_type IN ('AUCTION', 'AUCTION_WITH_BUY_NOW');"
    )
    op.create_check_constraint(
        "ck_products_auction_window_and_stock",
        "products",
        "(listing_type = 'FIXED_PRICE' AND auction_start_time IS NULL AND auction_end_time IS NULL) "
        "OR (listing_type IN ('AUCTION', 'AUCTION_WITH_BUY_NOW') "
        "AND auction_start_time IS NOT NULL AND auction_end_time IS NOT NULL "
        "AND auction_end_time > auction_start_time AND stock IN (0, 1))",
    )

    op.drop_constraint("orders_auction_id_key", "orders", type_="unique")
    op.drop_constraint("orders_auction_id_fkey", "orders", type_="foreignkey")
    op.drop_column("orders", "auction_id")
    op.add_column("orders", sa.Column("won_product_id", sa.UUID(), nullable=True))
    op.create_unique_constraint("orders_won_product_id_key", "orders", ["won_product_id"])
    op.create_foreign_key(
        "orders_won_product_id_fkey",
        "orders",
        "products",
        ["won_product_id"],
        ["id"],
        ondelete="RESTRICT",
    )

    op.drop_index("ix_bids_auction_created", table_name="bids")
    op.drop_index(op.f("ix_bids_auction_id"), table_name="bids")
    op.drop_index(op.f("ix_bids_bidder_id"), table_name="bids")
    op.drop_table("bids")

    op.create_table(
        "bids",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("product_id", sa.UUID(), nullable=False),
        sa.Column("bidder_id", sa.UUID(), nullable=False),
        sa.Column("amount", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("amount > 0", name="ck_bids_amount_positive"),
        sa.ForeignKeyConstraint(["bidder_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("product_id", "amount", name="uq_bids_product_amount"),
    )
    op.create_index("ix_bids_product_created", "bids", ["product_id", "created_at"], unique=False)
    op.create_index(op.f("ix_bids_product_id"), "bids", ["product_id"], unique=False)
    op.create_index(op.f("ix_bids_bidder_id"), "bids", ["bidder_id"], unique=False)

    op.drop_index(op.f("ix_auctions_winner_id"), table_name="auctions")
    op.drop_index("ix_auctions_status_end_time", table_name="auctions")
    op.drop_index(op.f("ix_auctions_product_id"), table_name="auctions")
    op.drop_index(op.f("ix_auctions_end_time"), table_name="auctions")
    op.drop_table("auctions")


def downgrade() -> None:
    """Downgrade schema."""
    raise NotImplementedError("Downgrade is not supported for auction-to-product merge.")
