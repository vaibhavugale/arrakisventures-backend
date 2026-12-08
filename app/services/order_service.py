import math
import uuid

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import selectinload
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.models.order import Order
from app.models.user import User
from app.schemas.order import OrderListResponse, OrderResponse


class OrderService:
    """Buyer order history queries with ownership enforcement."""

    async def list_orders(
        self,
        session: AsyncSession,
        current_user: User,
        *,
        page: int = 1,
        page_size: int = 20,
    ) -> OrderListResponse:
        """Return the logged-in buyer's orders sorted newest first."""
        count_stmt = select(func.count(Order.id)).where(Order.user_id == current_user.id)
        total = int((await session.exec(count_stmt)).one())

        offset = (page - 1) * page_size
        stmt = (
            select(Order)
            .where(Order.user_id == current_user.id)
            .options(selectinload(Order.items))
            .order_by(Order.created_at.desc(), Order.id.desc())
            .offset(offset)
            .limit(page_size)
        )
        rows = list((await session.exec(stmt)).all())
        total_pages = math.ceil(total / page_size) if total > 0 else 0
        return OrderListResponse(
            items=[OrderResponse.model_validate(row) for row in rows],
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
        )

    async def get_order(
        self,
        session: AsyncSession,
        current_user: User,
        order_id: uuid.UUID,
    ) -> OrderResponse:
        """Return a single order if it belongs to the logged-in buyer."""
        stmt = (
            select(Order)
            .where(Order.id == order_id)
            .options(selectinload(Order.items))
        )
        order = (await session.exec(stmt)).first()
        if order is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Order not found.",
            )
        if order.user_id != current_user.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to view this order.",
            )
        return OrderResponse.model_validate(order)

