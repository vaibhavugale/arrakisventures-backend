import uuid

from sqlalchemy import and_, case, func, or_
from sqlalchemy.orm import selectinload
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.enums.marketplace import ListingType, ProductStatus, UserRole
from app.models.base import utc_now
from app.models.category import Category
from app.models.product import Product
from app.models.product_image import ProductImage
from app.models.user import User
from app.schemas.product import ProductImageUpdate, ProductSortBy


def _escape_ilike(value: str) -> str:
    """Escape SQL LIKE wildcard characters in user search input."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class ProductRepository:
    """Database access layer for Product, Category, and ProductImage persistence."""

    async def get_category_by_id(
        self,
        session: AsyncSession,
        category_id: uuid.UUID,
    ) -> Category | None:
        """Fetch a category by primary key."""
        return await session.get(Category, category_id)

    async def get_product_by_id(
        self,
        session: AsyncSession,
        product_id: uuid.UUID,
        *,
        include_deleted: bool = False,
    ) -> Product | None:
        """Fetch a single product along with its images."""
        statement = (
            select(Product)
            .where(Product.id == product_id)
            .options(selectinload(Product.images))
            .execution_options(populate_existing=True)
        )
        if not include_deleted:
            statement = statement.where(Product.is_deleted.is_(False))

        result = await session.exec(statement)
        return result.first()

    async def create_product_with_images(
        self,
        session: AsyncSession,
        product: Product,
        images: list[ProductImage],
        attached_images: list[ProductImage] | None = None,
    ) -> Product:
        """Persist a new product and create or attach its images within a transaction."""
        try:
            session.add(product)
            await session.flush()
            for image in images:
                image.product_id = product.id
                session.add(image)
            for staged_image in attached_images or []:
                staged_image.product_id = product.id
                session.add(staged_image)
            await session.commit()
        except Exception:
            await session.rollback()
            raise

        created = await self.get_product_by_id(session, product.id)
        assert created is not None
        return created

    async def list_products(
        self,
        session: AsyncSession,
        *,
        page: int,
        page_size: int,
        search: str | None,
        category_id: uuid.UUID | None,
        category_slug: str | None = None,
        listing_type: ListingType | None,
        status: ProductStatus | None,
        sort_by: ProductSortBy,
        current_user: User | None,
    ) -> tuple[list[Product], int]:
        """List non-deleted products with visibility rules, filters, sorting, and pagination."""
        conditions: list[object] = [Product.is_deleted.is_(False)]

        if current_user is None or current_user.role == UserRole.BUYER:
            conditions.append(Product.status == ProductStatus.ACTIVE)
            if status is not None and status != ProductStatus.ACTIVE:
                conditions.append(Product.status == status)
        else:
            if status is None:
                conditions.append(
                    or_(
                        Product.status == ProductStatus.ACTIVE,
                        Product.seller_id == current_user.id,
                    )
                )
            elif status == ProductStatus.ACTIVE:
                conditions.append(Product.status == ProductStatus.ACTIVE)
            else:
                conditions.append(
                    and_(
                        Product.status == status,
                        Product.seller_id == current_user.id,
                    )
                )

        if search:
            pattern = f"%{_escape_ilike(search.strip())}%"
            conditions.append(
                or_(
                    Product.title.ilike(pattern, escape="\\"),
                    Product.description.ilike(pattern, escape="\\"),
                )
            )

        if category_id is not None:
            conditions.append(Product.category_id == category_id)

        if listing_type is not None:
            conditions.append(Product.listing_type == listing_type)

        count_stmt = select(func.count(Product.id))
        items_stmt = select(Product)

        if category_slug:
            normalized_slug = category_slug.strip().lower()
            count_stmt = count_stmt.join(Category, Product.category_id == Category.id)
            items_stmt = items_stmt.join(Category, Product.category_id == Category.id)
            conditions.append(func.lower(Category.slug) == normalized_slug)

        count_stmt = count_stmt.where(*conditions)  # type: ignore[arg-type]
        total = int((await session.exec(count_stmt)).one())

        effective_price = func.coalesce(Product.price, Product.starting_price)
        if sort_by in (ProductSortBy.PRICE, ProductSortBy.PRICE_ASC):
            order_clauses = (effective_price.asc(), Product.created_at.desc())
        elif sort_by == ProductSortBy.PRICE_DESC:
            order_clauses = (effective_price.desc(), Product.created_at.desc())
        elif sort_by == ProductSortBy.ENDING_SOON:
            is_auction_rank = case(
                (
                    Product.listing_type.in_(  # type: ignore[attr-defined]
                        [ListingType.AUCTION, ListingType.AUCTION_WITH_BUY_NOW]
                    ),
                    0,
                ),
                else_=1,
            )
            order_clauses = (
                is_auction_rank.asc(),
                Product.auction_end_time.asc().nulls_last(),  # type: ignore[union-attr]
                Product.created_at.asc(),
            )
        else:
            order_clauses = (Product.created_at.desc(), Product.id.desc())

        offset = (page - 1) * page_size
        items_stmt = (
            items_stmt
            .where(*conditions)  # type: ignore[arg-type]
            .options(selectinload(Product.images))
            .execution_options(populate_existing=True)
            .order_by(*order_clauses)
            .offset(offset)
            .limit(page_size)
        )
        items = list((await session.exec(items_stmt)).all())
        return items, total

    async def update_product_with_images(
        self,
        session: AsyncSession,
        product: Product,
        images_payload: list[ProductImageUpdate] | None,
        attached_images: list[ProductImage] | None = None,
    ) -> Product:
        """Persist product field updates and optionally synchronize product images."""
        try:
            product.updated_at = utc_now()
            session.add(product)
            if images_payload is not None:
                await self._sync_product_images(session, product, images_payload)
            elif attached_images is not None:
                await self._sync_attached_image_ids(session, product, attached_images)
            await session.commit()
        except Exception:
            await session.rollback()
            raise

        updated = await self.get_product_by_id(session, product.id)
        assert updated is not None
        return updated

    async def _sync_attached_image_ids(
        self,
        session: AsyncSession,
        product: Product,
        attached_images: list[ProductImage],
    ) -> None:
        keep_ids = {img.id for img in attached_images}
        product.images = [img for img in product.images if img.id in keep_ids]
        await session.flush()

        for img in attached_images:
            if img.product_id is None:
                img.product_id = product.id
                product.images.append(img)

    async def _sync_product_images(
        self,
        session: AsyncSession,
        product: Product,
        images_payload: list[ProductImageUpdate],
    ) -> None:
        existing_by_id = {img.id: img for img in product.images}
        incoming_ids = {img.id for img in images_payload if img.id is not None}

        # Delete removed images via delete-orphan cascade and flush before primary updates.
        product.images = [
            existing_img
            for existing_id, existing_img in existing_by_id.items()
            if existing_id in incoming_ids
        ]
        await session.flush()

        # Clear is_primary on retained rows before setting the target primary image
        # to avoid transient violations of uq_product_images_one_primary_per_product.
        for retained in product.images:
            if retained.is_primary:
                retained.is_primary = False
        await session.flush()

        for item in images_payload:
            if item.id is not None:
                retained = existing_by_id[item.id]
                retained.image_url = str(item.image_url)
                retained.display_order = item.display_order
                retained.is_primary = item.is_primary
            else:
                product.images.append(
                    ProductImage(
                        product_id=product.id,
                        image_url=str(item.image_url),
                        display_order=item.display_order,
                        is_primary=item.is_primary,
                    )
                )

    async def soft_delete_product(
        self,
        session: AsyncSession,
        product: Product,
    ) -> Product:
        """Mark a product as soft-deleted without removing the row."""
        try:
            product.is_deleted = True
            product.updated_at = utc_now()
            session.add(product)
            await session.commit()
            await session.refresh(product)
            return product
        except Exception:
            await session.rollback()
            raise

    async def get_similar_by_embedding(
        self,
        session: AsyncSession,
        *,
        target_product: Product,
        limit: int,
    ) -> list[Product]:
        """Return ACTIVE non-deleted products ranked by pgvector cosine similarity."""
        if target_product.embedding is None:
            return []

        distance_expr = Product.embedding.cosine_distance(target_product.embedding)  # type: ignore[union-attr]
        stmt = (
            select(Product)
            .where(
                Product.id != target_product.id,
                Product.is_deleted.is_(False),  # type: ignore[attr-defined]
                Product.status == ProductStatus.ACTIVE,
                Product.embedding.is_not(None),  # type: ignore[union-attr]
                distance_expr <= 0.45,
            )
            .options(selectinload(Product.images))
            .execution_options(populate_existing=True)
            .order_by(distance_expr.asc(), Product.created_at.desc())
            .limit(limit)
        )
        return list((await session.exec(stmt)).all())

    async def get_fallback_by_category(
        self,
        session: AsyncSession,
        *,
        target_product: Product,
        limit: int,
    ) -> list[Product]:
        """Return newest ACTIVE non-deleted products in the same category."""
        stmt = (
            select(Product)
            .where(
                Product.id != target_product.id,
                Product.is_deleted.is_(False),  # type: ignore[attr-defined]
                Product.status == ProductStatus.ACTIVE,
                Product.category_id == target_product.category_id,
            )
            .options(selectinload(Product.images))
            .execution_options(populate_existing=True)
            .order_by(Product.created_at.desc(), Product.id.desc())
            .limit(limit)
        )
        return list((await session.exec(stmt)).all())
