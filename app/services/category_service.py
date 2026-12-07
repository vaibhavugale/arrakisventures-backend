import math
import uuid

from fastapi import HTTPException, status
from sqlmodel.ext.asyncio.session import AsyncSession

from app.models.category import Category
from app.repositories.category_repository import CategoryRepository
from app.schemas.category import (
    CategoryCreate,
    CategoryDeleteResponse,
    CategoryListResponse,
    CategoryResponse,
    CategoryUpdate,
)


class CategoryService:
    """Business logic for Category CRUD operations."""

    def __init__(self, repository: CategoryRepository | None = None) -> None:
        self._repository = repository or CategoryRepository()

    async def list_categories(
        self,
        session: AsyncSession,
        *,
        page: int,
        page_size: int,
        search: str | None = None,
    ) -> CategoryListResponse:
        """Return paginated categories for public dropdowns and catalogue filters."""
        items, total = await self._repository.list_categories(
            session,
            page=page,
            page_size=page_size,
            search=search,
        )
        total_pages = math.ceil(total / page_size) if total > 0 else 0
        return CategoryListResponse(
            items=[CategoryResponse.model_validate(item) for item in items],
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
        )

    async def get_category(
        self,
        session: AsyncSession,
        category_id: uuid.UUID,
    ) -> CategoryResponse:
        """Fetch a single category by ID."""
        category = await self._repository.get_by_id(session, category_id)
        if category is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Category not found.",
            )
        return CategoryResponse.model_validate(category)

    async def create_category(
        self,
        session: AsyncSession,
        payload: CategoryCreate,
    ) -> CategoryResponse:
        """Create a new category after verifying unique name and slug."""
        assert payload.slug is not None
        conflict = await self._repository.get_by_name_or_slug(
            session,
            name=payload.name,
            slug=payload.slug,
        )
        if conflict is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A category with this name or slug already exists.",
            )

        category = Category(
            name=payload.name,
            slug=payload.slug,
            description=payload.description,
        )
        created = await self._repository.create(session, category)
        return CategoryResponse.model_validate(created)

    async def update_category(
        self,
        session: AsyncSession,
        category_id: uuid.UUID,
        payload: CategoryUpdate,
    ) -> CategoryResponse:
        """Update an existing category while preserving unique name and slug."""
        category = await self._repository.get_by_id(session, category_id)
        if category is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Category not found.",
            )

        if payload.name is not None or payload.slug is not None:
            conflict = await self._repository.get_by_name_or_slug(
                session,
                name=payload.name,
                slug=payload.slug,
                exclude_id=category_id,
            )
            if conflict is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="A category with this name or slug already exists.",
                )

        for field_name in ("name", "slug", "description"):
            if field_name in payload.model_fields_set:
                setattr(category, field_name, getattr(payload, field_name))

        updated = await self._repository.update(session, category)
        return CategoryResponse.model_validate(updated)

    async def delete_category(
        self,
        session: AsyncSession,
        category_id: uuid.UUID,
    ) -> CategoryDeleteResponse:
        """Delete a category if no products reference it."""
        category = await self._repository.get_by_id(session, category_id)
        if category is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Category not found.",
            )

        if await self._repository.has_products(session, category_id):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot delete category because products still reference it.",
            )

        await self._repository.delete(session, category)
        return CategoryDeleteResponse(
            message="Category deleted successfully.",
            id=category_id,
        )

