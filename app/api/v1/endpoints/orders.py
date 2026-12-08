import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.database import get_session
from app.core.dependencies import require_buyer
from app.models.user import User
from app.schemas.order import (
    CheckoutRequest,
    OrderListResponse,
    OrderResponse,
)
from app.services.checkout_service import CheckoutService
from app.services.order_service import OrderService

checkout_router = APIRouter()
orders_router = APIRouter()


def get_checkout_service() -> CheckoutService:
    """Provide the CheckoutService instance."""
    return CheckoutService()


def get_order_service() -> OrderService:
    """Provide the OrderService instance."""
    return OrderService()


@checkout_router.post(
    "",
    response_model=OrderResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Checkout cart with mocked payment",
    responses={
        400: {"description": "Cart is empty"},
        401: {"description": "Authentication required"},
        402: {"description": "Mocked payment failed"},
        403: {"description": "Only BUYER accounts can checkout"},
        409: {"description": "Out of stock or Buy Now unavailable"},
    },
)
async def checkout_cart(
    payload: CheckoutRequest,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_buyer),
    service: CheckoutService = Depends(get_checkout_service),
) -> OrderResponse:
    """Process the buyer's entire cart inside a single PostgreSQL transaction."""
    return await service.checkout(session, current_user, payload)


@orders_router.get(
    "",
    response_model=OrderListResponse,
    summary="List buyer's order history",
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Only BUYER accounts have orders"},
    },
)
async def list_orders(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_buyer),
    service: OrderService = Depends(get_order_service),
) -> OrderListResponse:
    """Return the logged-in buyer's orders sorted newest first."""
    return await service.list_orders(
        session,
        current_user,
        page=page,
        page_size=page_size,
    )


@orders_router.get(
    "/{order_id}",
    response_model=OrderResponse,
    summary="Get order details by ID",
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Order belongs to another user"},
        404: {"description": "Order not found"},
    },
)
async def get_order(
    order_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_buyer),
    service: OrderService = Depends(get_order_service),
) -> OrderResponse:
    """Return a single order belonging to the logged-in buyer."""
    return await service.get_order(session, current_user, order_id)

