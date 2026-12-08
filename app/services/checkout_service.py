from decimal import Decimal
import uuid

from fastapi import HTTPException, status
from sqlalchemy import update
from sqlalchemy.orm import selectinload
from sqlmodel import delete, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.enums.marketplace import (
    AuctionStatus,
    ListingType,
    OrderStatus,
    OrderType,
    ProductStatus,
)
from app.models.base import utc_now
from app.models.cart_item import CartItem
from app.models.order import Order
from app.models.order_item import OrderItem
from app.models.product import Product
from app.models.user import User
from app.schemas.order import CheckoutRequest, OrderResponse
from app.services.sse_service import auction_sse_broker


class CheckoutService:
    """Atomic, concurrency-safe cart checkout and mocked payment processor."""

    async def checkout(
        self,
        session: AsyncSession,
        current_user: User,
        payload: CheckoutRequest,
    ) -> OrderResponse:
        """Process the buyer's entire cart inside a single PostgreSQL transaction."""
        bought_now_events: list[tuple[uuid.UUID, Decimal]] = []

        try:
            cart_stmt = (
                select(CartItem)
                .where(CartItem.user_id == current_user.id)
                .order_by(CartItem.product_id.asc())
            )
            cart_items = list((await session.exec(cart_stmt)).all())
            if not cart_items:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Cart is empty.",
                )

            if payload.simulate_failure:
                raise HTTPException(
                    status_code=status.HTTP_402_PAYMENT_REQUIRED,
                    detail="Mocked payment failed.",
                )

            now = utc_now()
            total_amount = Decimal("0.00")
            line_items_data: list[tuple[Product, int, Decimal]] = []
            saw_fixed = False
            saw_buy_now = False

            for cart_item in cart_items:
                product = await session.get(Product, cart_item.product_id)
                if (
                    product is None
                    or product.is_deleted
                    or product.status != ProductStatus.ACTIVE
                ):
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="One or more items in your cart are no longer available.",
                    )

                if product.listing_type == ListingType.FIXED_PRICE:
                    saw_fixed = True
                    if product.price is None:
                        raise HTTPException(
                            status_code=status.HTTP_409_CONFLICT,
                            detail=f"{product.title} has no price configured.",
                        )
                    update_stmt = (
                        update(Product)
                        .where(
                            Product.id == product.id,
                            Product.stock >= cart_item.quantity,
                        )
                        .values(stock=Product.stock - cart_item.quantity, updated_at=now)
                    )
                    res = await session.exec(update_stmt)  # type: ignore[call-overload]
                    if res.rowcount == 0:
                        raise HTTPException(
                            status_code=status.HTTP_409_CONFLICT,
                            detail=f"Insufficient stock for {product.title}.",
                        )
                    unit_price = product.price
                elif product.listing_type == ListingType.AUCTION_WITH_BUY_NOW:
                    saw_buy_now = True
                    if cart_item.quantity != 1:
                        raise HTTPException(
                            status_code=status.HTTP_400_BAD_REQUEST,
                            detail=f"Buy Now item {product.title} must have quantity 1.",
                        )

                    # Lock the Product row directly so Buy Now and Bid cannot race
                    locked_stmt = (
                        select(Product)
                        .where(Product.id == product.id)
                        .with_for_update()
                    )
                    locked_product = (await session.exec(locked_stmt)).first()
                    if (
                        locked_product is None
                        or locked_product.is_deleted
                        or locked_product.status != ProductStatus.ACTIVE
                        or locked_product.auction_status != AuctionStatus.ACTIVE
                        or locked_product.auction_end_time is None
                        or now >= locked_product.auction_end_time
                        or locked_product.buy_now_price is None
                        or locked_product.stock < 1
                    ):
                        raise HTTPException(
                            status_code=status.HTTP_409_CONFLICT,
                            detail="Item is no longer available for Buy Now",
                        )

                    locked_product.stock = 0
                    locked_product.auction_status = AuctionStatus.BOUGHT_NOW
                    locked_product.winner_id = current_user.id
                    locked_product.is_paid = True
                    locked_product.updated_at = now
                    session.add(locked_product)

                    unit_price = locked_product.buy_now_price
                    bought_now_events.append((locked_product.id, unit_price))
                else:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Auction-only items cannot be checked out from cart.",
                    )

                line_total = (unit_price * cart_item.quantity).quantize(Decimal("0.01"))
                total_amount += line_total
                line_items_data.append((product, cart_item.quantity, unit_price))

            order_type = (
                OrderType.BUY_NOW
                if (saw_buy_now and not saw_fixed)
                else OrderType.CART
            )
            order = Order(
                user_id=current_user.id,
                won_product_id=None,
                order_type=order_type,
                status=OrderStatus.PAID,
                payment_method=payload.payment_method,
                payment_reference=f"MOCK-{uuid.uuid4()}",
                total_amount=total_amount.quantize(Decimal("0.01")),
            )
            session.add(order)
            await session.flush()

            for product, qty, unit_price in line_items_data:
                session.add(
                    OrderItem(
                        order_id=order.id,
                        product_id=product.id,
                        product_title=product.title,
                        quantity=qty,
                        unit_price=unit_price,
                        line_total=(unit_price * qty).quantize(Decimal("0.01")),
                    )
                )

            await session.exec(
                delete(CartItem).where(CartItem.user_id == current_user.id)  # type: ignore[arg-type]
            )
            await session.commit()
        except Exception:
            await session.rollback()
            raise

        for product_id, buy_now_price in bought_now_events:
            await auction_sse_broker.publish(
                product_id,
                "AUCTION_CLOSED",
                {
                    "product_id": str(product_id),
                    "auction_status": AuctionStatus.BOUGHT_NOW.value,
                    "winner_id": str(current_user.id),
                    "buy_now_price": str(buy_now_price),
                    "stock": 0,
                },
            )

        loaded_stmt = (
            select(Order)
            .where(Order.id == order.id)
            .options(selectinload(Order.items))
        )
        loaded_order = (await session.exec(loaded_stmt)).one()
        return OrderResponse.model_validate(loaded_order)
