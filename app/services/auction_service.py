from datetime import timedelta
import uuid

from fastapi import HTTPException, status
from sqlalchemy.orm import selectinload
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.enums.marketplace import (
    AuctionStatus,
    ListingType,
    OrderStatus,
    OrderType,
    ProductStatus,
)
from app.models.base import utc_now
from app.models.bid import Bid
from app.models.order import Order
from app.models.order_item import OrderItem
from app.models.product import Product
from app.models.user import User
from app.schemas.order import (
    BidHistoryItemResponse,
    BidHistoryResponse,
    BidResponse,
    CheckoutRequest,
    OrderResponse,
    PlaceBidRequest,
)
from app.schemas.product import ProductResponse
from app.schemas.user import mask_display_name
from app.services.sse_service import auction_sse_broker


class AuctionService:
    """Concurrency-safe bidding, bid history, auction close, and winner Pay Now on Product."""

    async def place_bid(
        self,
        session: AsyncSession,
        current_user: User,
        product_id: uuid.UUID,
        payload: PlaceBidRequest,
    ) -> BidResponse:
        """Place a bid using SELECT ... FOR UPDATE row locking on the Product."""
        try:
            stmt = (
                select(Product)
                .where(Product.id == product_id)
                .with_for_update()
            )
            product = (await session.exec(stmt)).first()
            if product is None or product.is_deleted or product.status != ProductStatus.ACTIVE:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Product not found.",
                )

            if product.listing_type not in (
                ListingType.AUCTION,
                ListingType.AUCTION_WITH_BUY_NOW,
            ):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Bidding is not enabled for FIXED_PRICE products.",
                )

            if product.seller_id == current_user.id:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Sellers cannot bid on their own listings.",
                )

            now = utc_now()
            if product.auction_status != AuctionStatus.ACTIVE or product.stock < 1:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Auction is no longer active.",
                )
            if product.auction_start_time is None or product.auction_end_time is None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Auction window is not configured.",
                )
            if now < product.auction_start_time:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Auction has not started yet.",
                )
            if now >= product.auction_end_time:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Auction has already ended.",
                )

            assert product.starting_price is not None
            assert product.min_bid_increment is not None
            min_required = (
                product.highest_bid + product.min_bid_increment
                if product.highest_bid is not None
                else product.starting_price
            )
            if payload.amount < min_required:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Bid must be at least {min_required}.",
                )

            # Anti-sniping: extend auction_end_time by 2 minutes if bid arrives in final 2 minutes
            if (product.auction_end_time - now) <= timedelta(minutes=2):
                product.auction_end_time = product.auction_end_time + timedelta(minutes=2)

            product.highest_bid = payload.amount
            product.highest_bidder_id = current_user.id
            product.updated_at = now

            bid = Bid(
                product_id=product.id,
                bidder_id=current_user.id,
                amount=payload.amount,
            )
            session.add(product)
            session.add(bid)
            await session.commit()
            await session.refresh(bid)
        except Exception:
            await session.rollback()
            raise

        await auction_sse_broker.publish(
            product.id,
            "BID_PLACED",
            {
                "product_id": str(product.id),
                "highest_bid": str(product.highest_bid),
                "auction_end_time": (
                    product.auction_end_time.isoformat()
                    if product.auction_end_time
                    else None
                ),
            },
        )
        return BidResponse.model_validate(bid)

    async def get_bid_history(
        self,
        session: AsyncSession,
        product_id: uuid.UUID,
    ) -> BidHistoryResponse:
        """Return bid history for a product with masked bidder names."""
        product = await session.get(Product, product_id)
        if product is None or product.is_deleted:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Product not found.",
            )

        stmt = (
            select(Bid)
            .where(Bid.product_id == product.id)
            .options(selectinload(Bid.bidder))
            .order_by(Bid.amount.desc(), Bid.created_at.desc())
        )
        bids = list((await session.exec(stmt)).all())
        items = [
            BidHistoryItemResponse(
                id=bid.id,
                product_id=bid.product_id,
                bidder_name=mask_display_name(bid.bidder.name) if bid.bidder else "B***r",
                amount=bid.amount,
                created_at=bid.created_at,
            )
            for bid in bids
        ]
        return BidHistoryResponse(
            product_id=product.id,
            auction_status=product.auction_status,
            highest_bid=product.highest_bid,
            auction_end_time=product.auction_end_time,
            items=items,
        )

    async def close_auction(
        self,
        session: AsyncSession,
        product_id: uuid.UUID,
    ) -> ProductResponse:
        """Close an ended auction on the server and assign winner or NO_SALE."""
        try:
            stmt = (
                select(Product)
                .where(Product.id == product_id)
                .options(selectinload(Product.images))
                .with_for_update()
            )
            product = (await session.exec(stmt)).first()
            if product is None or product.is_deleted:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Product not found.",
                )
            if product.listing_type == ListingType.FIXED_PRICE:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Fixed-price products cannot be closed as auctions.",
                )
            if product.auction_status != AuctionStatus.ACTIVE:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Auction is already {product.auction_status}.",
                )

            now = utc_now()
            if product.auction_end_time is not None and now < product.auction_end_time:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Auction has not reached its end time yet.",
                )

            if product.highest_bidder_id is not None:
                product.auction_status = AuctionStatus.SOLD
                product.winner_id = product.highest_bidder_id
            else:
                product.auction_status = AuctionStatus.NO_SALE
            product.stock = 0
            product.updated_at = now

            session.add(product)
            await session.commit()
            await session.refresh(product)
        except Exception:
            await session.rollback()
            raise

        await auction_sse_broker.publish(
            product.id,
            "AUCTION_CLOSED",
            {
                "product_id": str(product.id),
                "auction_status": product.auction_status.value if product.auction_status else None,
                "winner_id": str(product.winner_id) if product.winner_id else None,
                "highest_bid": str(product.highest_bid) if product.highest_bid else None,
                "stock": 0,
            },
        )
        return ProductResponse.model_validate(product)

    async def get_my_wins(
        self,
        session: AsyncSession,
        current_user: User,
    ) -> list[ProductResponse]:
        """Auto-close any ended auctions, then return all won products for the buyer."""
        now = utc_now()
        expired_stmt = (
            select(Product)
            .where(
                Product.is_deleted.is_(False),  # type: ignore[attr-defined]
                Product.auction_status == AuctionStatus.ACTIVE,
                Product.auction_end_time.is_not(None),  # type: ignore[union-attr]
                Product.auction_end_time <= now,  # type: ignore[operator]
            )
            .with_for_update(skip_locked=True)
        )
        expired = list((await session.exec(expired_stmt)).all())
        if expired:
            for item in expired:
                item.stock = 0
                if item.highest_bidder_id is not None:
                    item.auction_status = AuctionStatus.SOLD
                    item.winner_id = item.highest_bidder_id
                else:
                    item.auction_status = AuctionStatus.NO_SALE
                    item.winner_id = None
                item.updated_at = now
                session.add(item)
            await session.commit()

        stmt = (
            select(Product)
            .where(
                Product.is_deleted.is_(False),  # type: ignore[attr-defined]
                Product.winner_id == current_user.id,
                Product.auction_status.in_(  # type: ignore[union-attr]
                    [AuctionStatus.SOLD, AuctionStatus.BOUGHT_NOW]
                ),
            )
            .options(selectinload(Product.images))
            .order_by(Product.updated_at.desc())
        )
        rows = list((await session.exec(stmt)).all())
        return [ProductResponse.model_validate(row) for row in rows]

    async def pay_for_won_product(
        self,
        session: AsyncSession,
        current_user: User,
        product_id: uuid.UUID,
        payload: CheckoutRequest,
    ) -> OrderResponse:
        """Pay for a won auction product atomically using SELECT ... FOR UPDATE."""
        try:
            stmt = (
                select(Product)
                .where(Product.id == product_id)
                .with_for_update()
            )
            product = (await session.exec(stmt)).first()
            if product is None or product.is_deleted:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Product not found.",
                )

            if product.winner_id != current_user.id:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Only the auction winner can pay for this item.",
                )

            if product.auction_status != AuctionStatus.SOLD:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Item is not payable in status {product.auction_status}.",
                )

            if product.is_paid:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="This won auction has already been paid.",
                )

            existing_order = (
                await session.exec(
                    select(Order.id).where(Order.won_product_id == product.id)
                )
            ).first()
            if existing_order is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="An order already exists for this won auction.",
                )

            if payload.simulate_failure:
                raise HTTPException(
                    status_code=status.HTTP_402_PAYMENT_REQUIRED,
                    detail="Mocked payment declined.",
                )

            if product.highest_bid is None or product.highest_bid <= 0:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Auction has no valid winning bid amount.",
                )

            order = Order(
                user_id=current_user.id,
                won_product_id=product.id,
                order_type=OrderType.AUCTION_WIN,
                status=OrderStatus.PAID,
                payment_method=payload.payment_method,
                payment_reference=f"MOCK-{uuid.uuid4()}",
                total_amount=product.highest_bid,
            )
            session.add(order)
            await session.flush()

            session.add(
                OrderItem(
                    order_id=order.id,
                    product_id=product.id,
                    product_title=product.title,
                    quantity=1,
                    unit_price=product.highest_bid,
                    line_total=product.highest_bid,
                )
            )

            product.is_paid = True
            product.stock = 0
            product.updated_at = utc_now()
            session.add(product)
            await session.commit()
        except Exception:
            await session.rollback()
            raise

        loaded_stmt = (
            select(Order)
            .where(Order.id == order.id)
            .options(selectinload(Order.items))
        )
        loaded_order = (await session.exec(loaded_stmt)).one()
        return OrderResponse.model_validate(loaded_order)
