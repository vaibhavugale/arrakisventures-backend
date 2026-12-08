import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.database import get_session
from app.core.dependencies import (
    get_optional_current_user,
    require_product_manager,
)
from app.enums.marketplace import ListingType, ProductStatus
from app.models.user import User
from app.schemas.product import (
    ProductCreate,
    ProductDeleteResponse,
    ProductListResponse,
    ProductResponse,
    ProductSortBy,
    ProductUpdate,
)
from app.services.product_service import ProductService

router = APIRouter()


def get_product_service() -> ProductService:
    """Provide the ProductService instance."""
    return ProductService()


@router.post(
    "",
    response_model=ProductResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new product",
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Insufficient permissions"},
        404: {"description": "Category not found"},
        422: {"description": "Validation error"},
    },
)
async def create_product(
    payload: ProductCreate,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_product_manager),
    service: ProductService = Depends(get_product_service),
) -> ProductResponse:
    """Create a DRAFT product owned by the authenticated seller/admin."""
    return await service.create_product(session, current_user, payload)


@router.get(
    "",
    response_model=ProductListResponse,
    summary="List products with pagination, search, filters, and sorting",
)
async def list_products(
    page: int = Query(default=1, ge=1, description="1-based page number"),
    page_size: int = Query(
        default=20,
        ge=1,
        le=100,
        description="Number of products per page",
    ),
    search: str | None = Query(
        default=None,
        min_length=1,
        max_length=200,
        description="Keyword search across product title and description",
    ),
    category_id: uuid.UUID | None = Query(
        default=None,
        description="Filter by category UUID",
    ),
    category_slug: str | None = Query(
        default=None,
        min_length=1,
        max_length=120,
        description="Filter by category slug",
    ),
    listing_type: ListingType | None = Query(
        default=None,
        description="Filter by listing type",
    ),
    product_status: ProductStatus | None = Query(
        default=None,
        alias="status",
        description="Filter by product status (drafts/inactive visible only to owner)",
    ),
    sort_by: ProductSortBy = Query(
        default=ProductSortBy.NEWEST,
        description="Sort order: newest, price, price_asc, price_desc, or ending_soon",
    ),
    session: AsyncSession = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user),
    service: ProductService = Depends(get_product_service),
) -> ProductListResponse:
    """Return non-deleted products visible to the caller."""
    return await service.list_products(
        session,
        current_user,
        page=page,
        page_size=page_size,
        search=search,
        category_id=category_id,
        category_slug=category_slug,
        listing_type=listing_type,
        product_status=product_status,
        sort_by=sort_by,
    )


@router.get(
    "/{product_id}",
    response_model=ProductResponse,
    summary="Get product details by ID",
    responses={
        403: {"description": "Draft/inactive product belongs to another seller"},
        404: {"description": "Product not found or deleted"},
    },
)
async def get_product(
    product_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user),
    service: ProductService = Depends(get_product_service),
) -> ProductResponse:
    """Retrieve a single non-deleted product and its images."""
    return await service.get_product_by_id(session, current_user, product_id)


@router.put(
    "/{product_id}",
    response_model=ProductResponse,
    summary="Update an existing product",
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Insufficient permissions"},
        404: {"description": "Product or category not found"},
        422: {"description": "Validation error"},
    },
)
async def update_product(
    product_id: uuid.UUID,
    payload: ProductUpdate,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_product_manager),
    service: ProductService = Depends(get_product_service),
) -> ProductResponse:
    """Update product fields, pricing, category, status, and images."""
    return await service.update_product(session, current_user, product_id, payload)


@router.delete(
    "/{product_id}",
    response_model=ProductDeleteResponse,
    summary="Soft-delete a product",
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Insufficient permissions"},
        404: {"description": "Product not found"},
    },
)
async def delete_product(
    product_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_product_manager),
    service: ProductService = Depends(get_product_service),
) -> ProductDeleteResponse:
    """Soft-delete a product by setting is_deleted to true."""
    return await service.delete_product(session, current_user, product_id)

