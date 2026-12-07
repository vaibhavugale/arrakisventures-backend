import uuid

from sqlalchemy import func, or_
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.models.category import Category
from app.models.product import Product


def _escape_ilike(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class CategoryRepository:
    """Database access layer for Category CRUD operations."""

    async def get_by_id(
        self,
        session: AsyncSession,
        category_id: uuid.UUID,
    ) -> Category | None:
        """Fetch a category by primary key."""
        return await session.get(Category, category_id)

    async def get_by_name_or_slug(
        self,
        session: AsyncSession,
        *,
        name: str | None = None,
        slug: str | None = None,
        exclude_id: uuid.UUID | None = None,
    ) -> Category | None:
        """Find a category matching name (case-insensitive) or slug."""
        filters: list[object] = []
        if name is not None:
            filters.append(func.lower(Category.name) == name.strip().lower())
        if slug is not None:
            filters.append(func.lower(Category.slug) == slug.strip().lower())
        if not filters:
            return None

        stmt = select(Category).where(or_(*filters))  # type: ignore[arg-type]
        if exclude_id is not None:
            stmt = stmt.where(Category.id != exclude_id)
        return (await session.exec(stmt)).first()

    async def list_categories(
        self,
        session: AsyncSession,
        *,
        page: int,
        page_size: int,
        search: str | None = None,
    ) -> tuple[list[Category], int]:
        """List categories ordered alphabetically with optional keyword search."""
        conditions: list[object] = []
        if search:
            pattern = f"%{_escape_ilike(search.strip())}%"
            conditions.append(
                or_(
                    Category.name.ilike(pattern, escape="\\"),
                    Category.slug.ilike(pattern, escape="\\"),
                )
            )

        count_stmt = select(func.count(Category.id)).where(*conditions)  # type: ignore[arg-type]
        total = int((await session.exec(count_stmt)).one())

        offset = (page - 1) * page_size
        items_stmt = (
            select(Category)
            .where(*conditions)  # type: ignore[arg-type]
            .order_by(Category.name.asc(), Category.id.asc())
            .offset(offset)
            .limit(page_size)
        )
        items = list((await session.exec(items_stmt)).all())
        return items, total

    async def create(self, session: AsyncSession, category: Category) -> Category:
        """Persist a new category."""
        try:
            session.add(category)
            await session.commit()
            await session.refresh(category)
            return category
        except Exception:
            await session.rollback()
            raise

    async def update(self, session: AsyncSession, category: Category) -> Category:
        """Persist updates to an existing category."""
        try:
            session.add(category)
            await session.commit()
            await session.refresh(category)
            return category
        except Exception:
            await session.rollback()
            raise

    async def has_products(
        self,
        session: AsyncSession,
        category_id: uuid.UUID,
    ) -> bool:
        """Return True if any products reference this category."""
        stmt = select(Product.id).where(Product.category_id == category_id).limit(1)
        return (await session.exec(stmt)).first() is not None

    async def delete(self, session: AsyncSession, category: Category) -> None:
        """Delete a category from PostgreSQL."""
        try:
            await session.delete(category)
            await session.commit()
        except Exception:
            await session.rollback()
            raise

