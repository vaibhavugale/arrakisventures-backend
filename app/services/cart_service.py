from decimal import Decimal
import uuid

from fastapi import HTTPException, status
from sqlalchemy.orm import selectinload
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.enums.marketplace import AuctionStatus, ListingType, ProductStatus
from app.models.base import utc_now
from app.models.cart_item import CartItem
from app.models.product import Product
from app.models.user import User
from app.schemas.cart import (
    CartItemAddRequest,
    CartItemResponse,
    CartItemUpdateRequest,
    CartResponse,
)


class CartService:
    """Buyer shopping cart operations with listing-type and stock validation."""

    async def get_cart(
        self,
        session: AsyncSession,
        current_user: User,
    ) -> CartResponse:
        """Return the buyer's cart items with live product details and subtotal."""
        stmt = (
            select(CartItem)
            .where(CartItem.user_id == current_user.id)
            .options(selectinload(CartItem.product).selectinload(Product.images))
            .order_by(CartItem.created_at.asc(), CartItem.id.asc())
        )
        cart_rows = list((await session.exec(stmt)).all())

        items: list[CartItemResponse] = []
        subtotal = Decimal("0.00")
        total_items = 0

        for row in cart_rows:
            product = row.product
            if product is None or product.is_deleted:
                continue

            unit_price = (
                product.buy_now_price
                if product.listing_type == ListingType.AUCTION_WITH_BUY_NOW
                else product.price
            )
            if unit_price is None:
                continue

            sorted_images = sorted(
                product.images,
                key=lambda img: (not img.is_primary, img.display_order, img.created_at),
            )
            primary_image_url = sorted_images[0].image_url if sorted_images else None
            line_total = (unit_price * row.quantity).quantize(Decimal("0.01"))
            subtotal += line_total
            total_items += row.quantity

            items.append(
                CartItemResponse(
                    id=row.id,
                    product_id=product.id,
                    title=product.title,
                    primary_image_url=primary_image_url,
                    unit_price=unit_price,
                    quantity=row.quantity,
                    line_total=line_total,
                    available_stock=product.stock,
                    listing_type=product.listing_type,
                )
            )

        return CartResponse(
            items=items,
            subtotal=subtotal.quantize(Decimal("0.01")),
            total_items=total_items,
        )

    async def add_item(
        self,
        session: AsyncSession,
        current_user: User,
        payload: CartItemAddRequest,
    ) -> CartResponse:
        """Add a product to cart or increment existing quantity."""
        product = await session.get(Product, payload.product_id)
        if product is None or product.is_deleted or product.status != ProductStatus.ACTIVE:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Product not found.",
            )

        existing = (
            await session.exec(
                select(CartItem).where(
                    CartItem.user_id == current_user.id,
                    CartItem.product_id == product.id,
                )
            )
        ).first()
        requested_total_qty = (existing.quantity if existing else 0) + payload.quantity

        self._validate_product_for_cart(
            product=product,
            requested_total_qty=requested_total_qty,
        )

        if existing is not None:
            existing.quantity = requested_total_qty
            existing.updated_at = utc_now()
            session.add(existing)
        else:
            session.add(
                CartItem(
                    user_id=current_user.id,
                    product_id=product.id,
                    quantity=payload.quantity,
                )
            )

        await session.commit()
        return await self.get_cart(session, current_user)

    async def update_item(
        self,
        session: AsyncSession,
        current_user: User,
        item_id: uuid.UUID,
        payload: CartItemUpdateRequest,
    ) -> CartResponse:
        """Update cart item quantity or remove item when quantity <= 0."""
        item = await session.get(CartItem, item_id)
        if item is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Cart item not found.",
            )
        if item.user_id != current_user.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to modify this cart item.",
            )

        if payload.quantity <= 0:
            await session.delete(item)
            await session.commit()
            return await self.get_cart(session, current_user)

        product = await session.get(Product, item.product_id)
        if product is None or product.is_deleted or product.status != ProductStatus.ACTIVE:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Product not found.",
            )

        self._validate_product_for_cart(
            product=product,
            requested_total_qty=payload.quantity,
        )

        item.quantity = payload.quantity
        item.updated_at = utc_now()
        session.add(item)
        await session.commit()
        return await self.get_cart(session, current_user)

    async def remove_item(
        self,
        session: AsyncSession,
        current_user: User,
        item_id: uuid.UUID,
    ) -> CartResponse:
        """Remove a cart item belonging to the current buyer."""
        item = await session.get(CartItem, item_id)
        if item is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Cart item not found.",
            )
        if item.user_id != current_user.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to remove this cart item.",
            )

        await session.delete(item)
        await session.commit()
        return await self.get_cart(session, current_user)

    @staticmethod
    def _validate_product_for_cart(
        *,
        product: Product,
        requested_total_qty: int,
    ) -> None:
        if product.listing_type == ListingType.AUCTION:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Auction-only items cannot be added to cart; place a bid instead",
            )

        if product.listing_type == ListingType.FIXED_PRICE:
            if requested_total_qty > product.stock:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Insufficient stock for {product.title} (available: {product.stock}).",
                )
            return

        if product.listing_type == ListingType.AUCTION_WITH_BUY_NOW:
            if requested_total_qty != 1:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Buy Now auction items must have quantity == 1.",
                )
            now = utc_now()
            if (
                product.auction_status != AuctionStatus.ACTIVE
                or product.auction_end_time is None
                or now >= product.auction_end_time
                or product.buy_now_price is None
                or product.stock < 1
            ):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Item is no longer available for Buy Now.",
                )
