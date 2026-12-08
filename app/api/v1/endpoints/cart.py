import uuid

from fastapi import APIRouter, Depends, status
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.database import get_session
from app.core.dependencies import require_buyer
from app.models.user import User
from app.schemas.cart import (
    CartItemAddRequest,
    CartItemUpdateRequest,
    CartResponse,
)
from app.services.cart_service import CartService

router = APIRouter()


def get_cart_service() -> CartService:
    """Provide the CartService instance."""
    return CartService()


@router.get(
    "",
    response_model=CartResponse,
    summary="Get current buyer's cart",
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Only BUYER accounts can access cart"},
    },
)
async def get_cart(
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_buyer),
    service: CartService = Depends(get_cart_service),
) -> CartResponse:
    """Return current buyer's cart items with live product details and subtotal."""
    return await service.get_cart(session, current_user)


@router.post(
    "/items",
    response_model=CartResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add product to cart",
    responses={
        400: {"description": "Invalid listing type or quantity"},
        401: {"description": "Authentication required"},
        403: {"description": "Only BUYER accounts can access cart"},
        404: {"description": "Product not found"},
        409: {"description": "Insufficient stock or Buy Now unavailable"},
    },
)
async def add_cart_item(
    payload: CartItemAddRequest,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_buyer),
    service: CartService = Depends(get_cart_service),
) -> CartResponse:
    """Add { product_id, quantity } to cart or increment existing quantity."""
    return await service.add_item(session, current_user, payload)


@router.patch(
    "/items/{item_id}",
    response_model=CartResponse,
    summary="Update cart item quantity",
    responses={
        400: {"description": "Invalid quantity for listing type"},
        401: {"description": "Authentication required"},
        403: {"description": "Not authorized"},
        404: {"description": "Cart item or product not found"},
        409: {"description": "Insufficient stock"},
    },
)
async def update_cart_item(
    item_id: uuid.UUID,
    payload: CartItemUpdateRequest,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_buyer),
    service: CartService = Depends(get_cart_service),
) -> CartResponse:
    """Update cart item quantity (if quantity <= 0, removes the item)."""
    return await service.update_item(session, current_user, item_id, payload)


@router.delete(
    "/items/{item_id}",
    response_model=CartResponse,
    summary="Remove item from cart",
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Not authorized"},
        404: {"description": "Cart item not found"},
    },
)
async def remove_cart_item(
    item_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_buyer),
    service: CartService = Depends(get_cart_service),
) -> CartResponse:
    """Remove an item from the buyer's cart."""
    return await service.remove_item(session, current_user, item_id)

