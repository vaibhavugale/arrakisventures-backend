import math
import uuid

from fastapi import BackgroundTasks, HTTPException, status
from sqlmodel.ext.asyncio.session import AsyncSession

from app.enums.marketplace import (
    AuctionStatus,
    EmbeddingStatus,
    IngestionOperation,
    IngestionStatus,
    ListingType,
    ProductStatus,
    UserRole,
)
from app.models.base import utc_now
from app.models.ingestion_job import IngestionJob
from app.models.product import Product
from app.models.product_image import ProductImage
from app.models.user import User
from app.repositories.product_image_repository import ProductImageRepository
from app.repositories.product_repository import ProductRepository
from app.schemas.product import (
    ProductCreate,
    ProductDeleteResponse,
    ProductListResponse,
    ProductResponse,
    ProductSortBy,
    ProductUpdate,
    validate_auction_window_and_stock,
    validate_listing_pricing,
)
from app.services.ai_provider import AIProvider

PRICING_FIELDS = (
    "price",
    "starting_price",
    "buy_now_price",
    "min_bid_increment",
)


class ProductService:
    """Business logic and authorization layer for Product CRUD operations."""

    def __init__(
        self,
        repository: ProductRepository | None = None,
        image_repository: ProductImageRepository | None = None,
    ) -> None:
        self._repository = repository or ProductRepository()
        self._image_repository = image_repository or ProductImageRepository()

    async def create_product(
        self,
        session: AsyncSession,
        current_user: User,
        payload: ProductCreate,
        *,
        background_tasks: BackgroundTasks | None = None,
        ai_provider: AIProvider | None = None,
    ) -> ProductResponse:
        """Create a new DRAFT product owned by the authenticated user."""
        category = await self._repository.get_category_by_id(session, payload.category_id)
        if category is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Category not found.",
            )

        product = Product(
            seller_id=current_user.id,
            category_id=payload.category_id,
            title=payload.title,
            description=payload.description,
            listing_type=payload.listing_type,
            price=payload.price,
            starting_price=payload.starting_price,
            buy_now_price=payload.buy_now_price,
            min_bid_increment=payload.min_bid_increment,
            auction_start_time=payload.auction_start_time,
            auction_end_time=payload.auction_end_time,
            auction_status=(
                AuctionStatus.ACTIVE
                if payload.listing_type != ListingType.FIXED_PRICE
                else None
            ),
            is_paid=False,
            stock=payload.stock,
            specifications=payload.specifications,
            status=ProductStatus.DRAFT,
            embedding_status=EmbeddingStatus.PENDING,
            embedding_attempts=0,
            next_retry_at=utc_now(),
            embedding_error=None,
        )
        images = [
            ProductImage(
                image_url=str(img.image_url),
                display_order=img.display_order,
                is_primary=img.is_primary,
            )
            for img in payload.images
        ]

        attached_images = await self._resolve_images_for_attachment(
            session,
            payload.image_ids,
        )

        created = await self._repository.create_product_with_images(
            session,
            product,
            images,
            attached_images=attached_images,
        )
        session.add(
            IngestionJob(
                product_id=created.id,
                operation=IngestionOperation.CREATE,
                status=IngestionStatus.PENDING,
            )
        )
        await session.commit()
        return ProductResponse.model_validate(created)

    async def list_products(
        self,
        session: AsyncSession,
        current_user: User | None,
        *,
        page: int,
        page_size: int,
        search: str | None,
        category_id: uuid.UUID | None,
        category_slug: str | None = None,
        listing_type: ListingType | None,
        product_status: ProductStatus | None,
        sort_by: ProductSortBy,
    ) -> ProductListResponse:
        """List non-deleted products according to caller visibility and filters."""
        items, total = await self._repository.list_products(
            session,
            page=page,
            page_size=page_size,
            search=search,
            category_id=category_id,
            category_slug=category_slug,
            listing_type=listing_type,
            status=product_status,
            sort_by=sort_by,
            current_user=current_user,
        )
        total_pages = math.ceil(total / page_size) if total > 0 else 0
        return ProductListResponse(
            items=[ProductResponse.model_validate(item) for item in items],
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
        )

    async def get_product_by_id(
        self,
        session: AsyncSession,
        current_user: User | None,
        product_id: uuid.UUID,
    ) -> ProductResponse:
        """Retrieve a non-deleted product while enforcing draft/inactive visibility rules."""
        product = await self._repository.get_product_by_id(session, product_id)
        if product is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Product not found.",
            )

        if product.status != ProductStatus.ACTIVE:
            if current_user is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Product not found.",
                )
            if product.seller_id != current_user.id:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="You do not have permission to view this product.",
                )

        return ProductResponse.model_validate(product)

    async def update_product(
        self,
        session: AsyncSession,
        current_user: User,
        product_id: uuid.UUID,
        payload: ProductUpdate,
        *,
        background_tasks: BackgroundTasks | None = None,
        ai_provider: AIProvider | None = None,
    ) -> ProductResponse:
        """Update an existing non-deleted product after ownership and pricing checks."""
        product = await self._repository.get_product_by_id(session, product_id)
        if product is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Product not found.",
            )

        self._ensure_can_manage(product, current_user)

        if payload.category_id is not None and payload.category_id != product.category_id:
            category = await self._repository.get_category_by_id(
                session,
                payload.category_id,
            )
            if category is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Category not found.",
                )

        if payload.images is not None:
            existing_image_ids = {img.id for img in product.images}
            unknown_ids = [
                str(img.id)
                for img in payload.images
                if img.id is not None and img.id not in existing_image_ids
            ]
            if unknown_ids:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=f"Unknown product image ids: {', '.join(unknown_ids)}",
                )

        effective_listing_type = payload.listing_type or product.listing_type
        listing_type_changed = (
            payload.listing_type is not None
            and payload.listing_type != product.listing_type
        )
        effective_pricing = {}
        for field_name in PRICING_FIELDS:
            if field_name in payload.model_fields_set:
                effective_pricing[field_name] = getattr(payload, field_name)
            elif listing_type_changed:
                effective_pricing[field_name] = None
            else:
                effective_pricing[field_name] = getattr(product, field_name)

        effective_start_time = (
            payload.auction_start_time
            if "auction_start_time" in payload.model_fields_set
            else (None if listing_type_changed else product.auction_start_time)
        )
        effective_end_time = (
            payload.auction_end_time
            if "auction_end_time" in payload.model_fields_set
            else (None if listing_type_changed else product.auction_end_time)
        )
        effective_stock = (
            payload.stock
            if "stock" in payload.model_fields_set and payload.stock is not None
            else (
                1
                if listing_type_changed
                and effective_listing_type != ListingType.FIXED_PRICE
                else product.stock
            )
        )

        try:
            validate_listing_pricing(
                listing_type=effective_listing_type,
                price=effective_pricing["price"],
                starting_price=effective_pricing["starting_price"],
                buy_now_price=effective_pricing["buy_now_price"],
                min_bid_increment=effective_pricing["min_bid_increment"],
            )
            validate_auction_window_and_stock(
                listing_type=effective_listing_type,
                stock=effective_stock,
                auction_start_time=effective_start_time,
                auction_end_time=effective_end_time,
                enforce_active_stock_one=(
                    effective_listing_type != ListingType.FIXED_PRICE
                    and (product.auction_status in (None, AuctionStatus.ACTIVE))
                ),
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=str(exc),
            ) from exc

        embedding_relevant_changed = (
            ("title" in payload.model_fields_set and payload.title != product.title)
            or (
                "description" in payload.model_fields_set
                and payload.description != product.description
            )
            or (
                "category_id" in payload.model_fields_set
                and payload.category_id != product.category_id
            )
            or (
                "specifications" in payload.model_fields_set
                and payload.specifications != product.specifications
            )
        )

        for field_name in (
            "title",
            "description",
            "category_id",
            "listing_type",
            "stock",
            "specifications",
            "status",
        ):
            if field_name in payload.model_fields_set:
                setattr(product, field_name, getattr(payload, field_name))

        for field_name, value in effective_pricing.items():
            setattr(product, field_name, value)

        product.auction_start_time = effective_start_time
        product.auction_end_time = effective_end_time
        product.stock = effective_stock
        if effective_listing_type == ListingType.FIXED_PRICE:
            product.auction_status = None
        elif product.auction_status is None:
            product.auction_status = AuctionStatus.ACTIVE

        if embedding_relevant_changed:
            product.embedding_status = EmbeddingStatus.PENDING
            product.embedding_attempts = 0
            product.next_retry_at = utc_now()
            product.embedding_error = None

        attached_images: list[ProductImage] | None = None
        if payload.image_ids is not None:
            attached_images = await self._resolve_images_for_attachment(
                session,
                payload.image_ids,
                target_product_id=product.id,
            )

        updated = await self._repository.update_product_with_images(
            session,
            product,
            payload.images,
            attached_images=attached_images,
        )
        if embedding_relevant_changed:
            session.add(
                IngestionJob(
                    product_id=updated.id,
                    operation=IngestionOperation.UPDATE,
                    status=IngestionStatus.PENDING,
                )
            )
            await session.commit()
        return ProductResponse.model_validate(updated)

    async def delete_product(
        self,
        session: AsyncSession,
        current_user: User,
        product_id: uuid.UUID,
    ) -> ProductDeleteResponse:
        """Soft-delete a product owned by the user or managed by an admin."""
        product = await self._repository.get_product_by_id(session, product_id)
        if product is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Product not found.",
            )

        self._ensure_can_manage(product, current_user)

        deleted = await self._repository.soft_delete_product(session, product)
        session.add(
            IngestionJob(
                product_id=deleted.id,
                operation=IngestionOperation.DELETE,
                status=IngestionStatus.PENDING,
            )
        )
        await session.commit()
        return ProductDeleteResponse(
            message="Product deleted successfully.",
            id=deleted.id,
            is_deleted=deleted.is_deleted,
        )

    async def _resolve_images_for_attachment(
        self,
        session: AsyncSession,
        image_ids: list[uuid.UUID],
        *,
        target_product_id: uuid.UUID | None = None,
    ) -> list[ProductImage]:
        if not image_ids:
            return []

        found = await self._image_repository.get_by_ids(session, image_ids)
        by_id = {img.id: img for img in found}
        missing = [str(image_id) for image_id in image_ids if image_id not in by_id]
        if missing:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Unknown product_image ids: {', '.join(missing)}",
            )

        ordered: list[ProductImage] = []
        primary_count = 0
        for image_id in image_ids:
            img = by_id[image_id]
            if img.product_id is not None and img.product_id != target_product_id:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Product image {img.id} is already attached to another product.",
                )
            if img.is_primary:
                primary_count += 1
            ordered.append(img)

        if primary_count > 1:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="At most one attached product image can be marked as primary.",
            )
        return ordered

    @staticmethod
    def _ensure_can_manage(product: Product, current_user: User) -> None:
        if (
            current_user.role != UserRole.SUPER_ADMIN
            and product.seller_id != current_user.id
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to modify this product.",
            )

