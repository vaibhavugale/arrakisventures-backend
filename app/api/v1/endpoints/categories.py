import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.database import get_session
from app.core.dependencies import require_super_admin
from app.models.user import User
from app.schemas.category import (
    CategoryCreate,
    CategoryDeleteResponse,
    CategoryListResponse,
    CategoryResponse,
    CategoryUpdate,
)
from app.services.category_service import CategoryService

router = APIRouter()


def get_category_service() -> CategoryService:
    """Provide the CategoryService instance."""
    return CategoryService()


@router.get(
    "",
    response_model=CategoryListResponse,
    summary="List categories",
)
async def list_categories(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    search: str | None = Query(default=None, min_length=1, max_length=100),
    session: AsyncSession = Depends(get_session),
    service: CategoryService = Depends(get_category_service),
) -> CategoryListResponse:
    """List catalogue categories for dropdowns and filters (public)."""
    return await service.list_categories(
        session,
        page=page,
        page_size=page_size,
        search=search,
    )


@router.get(
    "/{category_id}",
    response_model=CategoryResponse,
    summary="Get category by ID",
    responses={404: {"description": "Category not found"}},
)
async def get_category(
    category_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    service: CategoryService = Depends(get_category_service),
) -> CategoryResponse:
    """Retrieve a single category by ID (public)."""
    return await service.get_category(session, category_id)


@router.post(
    "",
    response_model=CategoryResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a category (Super Admin only)",
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Super administrator permissions required"},
        409: {"description": "Category name or slug already exists"},
        422: {"description": "Validation error"},
    },
)
async def create_category(
    payload: CategoryCreate,
    session: AsyncSession = Depends(get_session),
    _current_user: User = Depends(require_super_admin),
    service: CategoryService = Depends(get_category_service),
) -> CategoryResponse:
    """Create a new product category."""
    return await service.create_category(session, payload)


@router.put(
    "/{category_id}",
    response_model=CategoryResponse,
    summary="Update a category (Super Admin only)",
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Super administrator permissions required"},
        404: {"description": "Category not found"},
        409: {"description": "Category name or slug already exists"},
        422: {"description": "Validation error"},
    },
)
async def update_category(
    category_id: uuid.UUID,
    payload: CategoryUpdate,
    session: AsyncSession = Depends(get_session),
    _current_user: User = Depends(require_super_admin),
    service: CategoryService = Depends(get_category_service),
) -> CategoryResponse:
    """Update an existing category."""
    return await service.update_category(session, category_id, payload)


@router.delete(
    "/{category_id}",
    response_model=CategoryDeleteResponse,
    summary="Delete a category (Super Admin only)",
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Super administrator permissions required"},
        404: {"description": "Category not found"},
        409: {"description": "Category is referenced by products"},
    },
)
async def delete_category(
    category_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    _current_user: User = Depends(require_super_admin),
    service: CategoryService = Depends(get_category_service),
) -> CategoryDeleteResponse:
    """Delete an unused category."""
    return await service.delete_category(session, category_id)

