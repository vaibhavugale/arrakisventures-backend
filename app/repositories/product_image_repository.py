import uuid

from sqlalchemy import update
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.models.product_image import ProductImage


class ProductImageRepository:
    """Database access layer for ProductImage CRUD operations."""

    async def list_images_by_product(
        self,
        session: AsyncSession,
        product_id: uuid.UUID,
    ) -> list[ProductImage]:
        """Return all images for a product ordered by display_order and creation time."""
        statement = (
            select(ProductImage)
            .where(ProductImage.product_id == product_id)
            .order_by(ProductImage.display_order.asc(), ProductImage.created_at.asc())
        )
        return list((await session.exec(statement)).all())

    async def get_by_id(
        self,
        session: AsyncSession,
        image_id: uuid.UUID,
    ) -> ProductImage | None:
        """Fetch a product image by primary key regardless of product attachment."""
        return await session.get(ProductImage, image_id)

    async def get_by_ids(
        self,
        session: AsyncSession,
        image_ids: list[uuid.UUID],
    ) -> list[ProductImage]:
        """Fetch multiple product images by their primary keys."""
        if not image_ids:
            return []
        statement = select(ProductImage).where(ProductImage.id.in_(image_ids))  # type: ignore[attr-defined]
        return list((await session.exec(statement)).all())

    async def get_image_by_id(
        self,
        session: AsyncSession,
        product_id: uuid.UUID,
        image_id: uuid.UUID,
    ) -> ProductImage | None:
        """Fetch a single product image scoped to its parent product."""
        statement = select(ProductImage).where(
            ProductImage.id == image_id,
            ProductImage.product_id == product_id,
        )
        return (await session.exec(statement)).first()

    async def create_image(
        self,
        session: AsyncSession,
        image: ProductImage,
    ) -> ProductImage:
        """Persist a new product image, clearing any existing primary image if needed."""
        try:
            if image.is_primary and image.product_id is not None:
                await self._clear_primary_flag(session, image.product_id)
            session.add(image)
            await session.commit()
            await session.refresh(image)
            return image
        except Exception:
            await session.rollback()
            raise

    async def update_image(
        self,
        session: AsyncSession,
        image: ProductImage,
        *,
        clear_other_primaries: bool,
    ) -> ProductImage:
        """Persist updates to an existing product image inside a transaction."""
        try:
            if clear_other_primaries and image.product_id is not None:
                await self._clear_primary_flag(
                    session,
                    image.product_id,
                    exclude_image_id=image.id,
                )
            session.add(image)
            await session.commit()
            await session.refresh(image)
            return image
        except Exception:
            await session.rollback()
            raise

    async def delete_image(
        self,
        session: AsyncSession,
        image: ProductImage,
    ) -> None:
        """Delete a product image row from PostgreSQL."""
        try:
            await session.delete(image)
            await session.commit()
        except Exception:
            await session.rollback()
            raise

    @staticmethod
    async def _clear_primary_flag(
        session: AsyncSession,
        product_id: uuid.UUID,
        *,
        exclude_image_id: uuid.UUID | None = None,
    ) -> None:
        stmt = (
            update(ProductImage)
            .where(
                ProductImage.product_id == product_id,
                ProductImage.is_primary.is_(True),  # type: ignore[attr-defined]
            )
            .values(is_primary=False)
        )
        if exclude_image_id is not None:
            stmt = stmt.where(ProductImage.id != exclude_image_id)
        await session.exec(stmt)  # type: ignore[call-overload]
        await session.flush()

