import uuid

from fastapi import HTTPException, UploadFile, status
from sqlmodel.ext.asyncio.session import AsyncSession

from app.enums.marketplace import ProductStatus, UserRole
from app.models.product import Product
from app.models.product_image import ProductImage
from app.models.user import User
from app.repositories.product_image_repository import ProductImageRepository
from app.repositories.product_repository import ProductRepository
from app.schemas.product import (
    ProductImageDeleteResponse,
    ProductImageResponse,
)
from app.services.cloudinary_service import CloudinaryService


class ProductImageService:
    """Business logic for ProductImage CRUD with Cloudinary storage."""

    def __init__(
        self,
        *,
        image_repository: ProductImageRepository | None = None,
        product_repository: ProductRepository | None = None,
        cloudinary_service: CloudinaryService | None = None,
    ) -> None:
        self._image_repo = image_repository or ProductImageRepository()
        self._product_repo = product_repository or ProductRepository()
        self._cloudinary = cloudinary_service or CloudinaryService()

    async def upload_standalone_image(
        self,
        session: AsyncSession,
        *,
        file: UploadFile,
        display_order: int,
        is_primary: bool,
    ) -> ProductImageResponse:
        """Upload an unattached image to Cloudinary and return its product_image id."""
        file_bytes = await self._cloudinary.validate_and_read_upload(file)

        image_id = uuid.uuid4()
        secure_url = await self._cloudinary.upload_image(
            file_bytes,
            product_id=None,
            image_id=image_id,
        )

        image = ProductImage(
            id=image_id,
            product_id=None,
            image_url=secure_url,
            display_order=display_order,
            is_primary=is_primary,
        )
        try:
            created = await self._image_repo.create_image(session, image)
        except Exception:
            await self._safe_delete_cloudinary_asset(secure_url)
            raise

        return ProductImageResponse.model_validate(created)

    async def delete_standalone_image(
        self,
        session: AsyncSession,
        current_user: User,
        image_id: uuid.UUID,
    ) -> ProductImageDeleteResponse:
        """Delete a staged image (or an attached image if caller owns its product)."""
        image = await self._image_repo.get_by_id(session, image_id)
        if image is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Product image not found.",
            )

        if image.product_id is not None:
            await self._get_manageable_product(session, current_user, image.product_id)

        image_url = image.image_url
        product_id = image.product_id
        await self._image_repo.delete_image(session, image)
        await self._cloudinary.delete_image_by_url(image_url)

        return ProductImageDeleteResponse(
            message="Product image deleted successfully.",
            id=image_id,
            product_id=product_id,
        )

    async def upload_product_image(
        self,
        session: AsyncSession,
        current_user: User,
        product_id: uuid.UUID,
        *,
        file: UploadFile,
        display_order: int,
        is_primary: bool,
    ) -> ProductImageResponse:
        """Upload an image to Cloudinary and persist its ProductImage record."""
        await self._get_manageable_product(session, current_user, product_id)
        file_bytes = await self._cloudinary.validate_and_read_upload(file)

        image_id = uuid.uuid4()
        secure_url = await self._cloudinary.upload_image(
            file_bytes,
            product_id=product_id,
            image_id=image_id,
        )

        image = ProductImage(
            id=image_id,
            product_id=product_id,
            image_url=secure_url,
            display_order=display_order,
            is_primary=is_primary,
        )
        try:
            created = await self._image_repo.create_image(session, image)
        except Exception:
            await self._safe_delete_cloudinary_asset(secure_url)
            raise

        return ProductImageResponse.model_validate(created)

    async def list_product_images(
        self,
        session: AsyncSession,
        current_user: User | None,
        product_id: uuid.UUID,
    ) -> list[ProductImageResponse]:
        """List all images for a visible non-deleted product."""
        await self._get_visible_product(session, current_user, product_id)
        images = await self._image_repo.list_images_by_product(session, product_id)
        return [ProductImageResponse.model_validate(img) for img in images]

    async def get_product_image(
        self,
        session: AsyncSession,
        current_user: User | None,
        product_id: uuid.UUID,
        image_id: uuid.UUID,
    ) -> ProductImageResponse:
        """Get a single image belonging to a visible non-deleted product."""
        await self._get_visible_product(session, current_user, product_id)
        image = await self._image_repo.get_image_by_id(session, product_id, image_id)
        if image is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Product image not found.",
            )
        return ProductImageResponse.model_validate(image)

    async def update_product_image(
        self,
        session: AsyncSession,
        current_user: User,
        product_id: uuid.UUID,
        image_id: uuid.UUID,
        *,
        file: UploadFile | None = None,
        display_order: int | None = None,
        is_primary: bool | None = None,
    ) -> ProductImageResponse:
        """Update image metadata and/or replace the image file on Cloudinary."""
        if file is None and display_order is None and is_primary is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="At least one of file, display_order, or is_primary must be provided.",
            )

        await self._get_manageable_product(session, current_user, product_id)
        image = await self._image_repo.get_image_by_id(session, product_id, image_id)
        if image is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Product image not found.",
            )

        old_url = image.image_url
        new_url: str | None = None
        if file is not None:
            file_bytes = await self._cloudinary.validate_and_read_upload(file)
            new_url = await self._cloudinary.upload_image(
                file_bytes,
                product_id=product_id,
                image_id=uuid.uuid4(),
            )
            image.image_url = new_url

        if display_order is not None:
            image.display_order = display_order
        if is_primary is not None:
            image.is_primary = is_primary

        clear_other_primaries = is_primary is True
        try:
            updated = await self._image_repo.update_image(
                session,
                image,
                clear_other_primaries=clear_other_primaries,
            )
        except Exception:
            if new_url is not None:
                await self._safe_delete_cloudinary_asset(new_url)
            raise

        if new_url is not None and old_url != new_url:
            await self._cloudinary.delete_image_by_url(old_url)

        return ProductImageResponse.model_validate(updated)

    async def delete_product_image(
        self,
        session: AsyncSession,
        current_user: User,
        product_id: uuid.UUID,
        image_id: uuid.UUID,
    ) -> ProductImageDeleteResponse:
        """Delete a product image from PostgreSQL and Cloudinary."""
        await self._get_manageable_product(session, current_user, product_id)
        image = await self._image_repo.get_image_by_id(session, product_id, image_id)
        if image is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Product image not found.",
            )

        image_url = image.image_url
        await self._image_repo.delete_image(session, image)
        await self._cloudinary.delete_image_by_url(image_url)

        return ProductImageDeleteResponse(
            message="Product image deleted successfully.",
            id=image_id,
            product_id=product_id,
        )

    async def _get_visible_product(
        self,
        session: AsyncSession,
        current_user: User | None,
        product_id: uuid.UUID,
    ) -> Product:
        product = await self._product_repo.get_product_by_id(session, product_id)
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
        return product

    async def _get_manageable_product(
        self,
        session: AsyncSession,
        current_user: User,
        product_id: uuid.UUID,
    ) -> Product:
        product = await self._product_repo.get_product_by_id(session, product_id)
        if product is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Product not found.",
            )
        if (
            current_user.role != UserRole.SUPER_ADMIN
            and product.seller_id != current_user.id
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to modify this product.",
            )
        return product

    async def _safe_delete_cloudinary_asset(self, image_url: str) -> None:
        try:
            await self._cloudinary.delete_image_by_url(image_url)
        except Exception:
            pass
