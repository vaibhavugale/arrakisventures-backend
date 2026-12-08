import uuid

from fastapi import APIRouter, Depends, File, Form, UploadFile, status
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.database import get_session
from app.core.dependencies import (
    get_optional_current_user,
    require_product_manager,
)
from app.models.user import User
from app.schemas.product import (
    ProductImageDeleteResponse,
    ProductImageMetadataUpdate,
    ProductImageResponse,
)
from app.services.cloudinary_service import CloudinaryService
from app.services.product_image_service import ProductImageService

router = APIRouter()
standalone_router = APIRouter()


def get_cloudinary_service() -> CloudinaryService:
    """Provide the CloudinaryService instance."""
    return CloudinaryService()


def get_product_image_service(
    cloudinary_service: CloudinaryService = Depends(get_cloudinary_service),
) -> ProductImageService:
    """Provide the ProductImageService instance."""
    return ProductImageService(cloudinary_service=cloudinary_service)


@router.post(
    "",
    response_model=ProductImageResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload a product image to Cloudinary",
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Insufficient permissions"},
        404: {"description": "Product not found"},
        422: {"description": "Invalid image file or parameters"},
        502: {"description": "Cloudinary upstream error"},
        503: {"description": "Cloudinary is not configured"},
    },
)
async def create_product_image(
    product_id: uuid.UUID,
    file: UploadFile = File(..., description="Image file (JPEG, PNG, WebP, GIF, AVIF)"),
    display_order: int = Form(default=0, ge=0),
    is_primary: bool = Form(default=False),
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_product_manager),
    service: ProductImageService = Depends(get_product_image_service),
) -> ProductImageResponse:
    """Upload a new image to Cloudinary and attach it to a product."""
    return await service.upload_product_image(
        session,
        current_user,
        product_id,
        file=file,
        display_order=display_order,
        is_primary=is_primary,
    )


@router.get(
    "",
    response_model=list[ProductImageResponse],
    summary="List all images for a product",
    responses={
        403: {"description": "Draft/inactive product belongs to another seller"},
        404: {"description": "Product not found"},
    },
)
async def list_product_images(
    product_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user),
    service: ProductImageService = Depends(get_product_image_service),
) -> list[ProductImageResponse]:
    """Return all ordered images for a visible non-deleted product."""
    return await service.list_product_images(session, current_user, product_id)


@router.get(
    "/{image_id}",
    response_model=ProductImageResponse,
    summary="Get a single product image by ID",
    responses={
        403: {"description": "Draft/inactive product belongs to another seller"},
        404: {"description": "Product or image not found"},
    },
)
async def get_product_image(
    product_id: uuid.UUID,
    image_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user),
    service: ProductImageService = Depends(get_product_image_service),
) -> ProductImageResponse:
    """Retrieve a single product image scoped to its product."""
    return await service.get_product_image(
        session,
        current_user,
        product_id,
        image_id,
    )


@router.put(
    "/{image_id}",
    response_model=ProductImageResponse,
    summary="Update or replace a product image (multipart)",
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Insufficient permissions"},
        404: {"description": "Product or image not found"},
        422: {"description": "Validation error"},
        502: {"description": "Cloudinary upstream error"},
        503: {"description": "Cloudinary is not configured"},
    },
)
async def update_product_image(
    product_id: uuid.UUID,
    image_id: uuid.UUID,
    file: UploadFile | None = File(default=None, description="Optional replacement image file"),
    display_order: int | None = Form(default=None, ge=0),
    is_primary: bool | None = Form(default=None),
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_product_manager),
    service: ProductImageService = Depends(get_product_image_service),
) -> ProductImageResponse:
    """Update product image metadata and/or replace the uploaded Cloudinary asset."""
    return await service.update_product_image(
        session,
        current_user,
        product_id,
        image_id,
        file=file,
        display_order=display_order,
        is_primary=is_primary,
    )


@router.patch(
    "/{image_id}",
    response_model=ProductImageResponse,
    summary="Update product image metadata (JSON)",
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Insufficient permissions"},
        404: {"description": "Product or image not found"},
        422: {"description": "Validation error"},
    },
)
async def patch_product_image_metadata(
    product_id: uuid.UUID,
    image_id: uuid.UUID,
    payload: ProductImageMetadataUpdate,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_product_manager),
    service: ProductImageService = Depends(get_product_image_service),
) -> ProductImageResponse:
    """Update display_order or is_primary without re-uploading the image file."""
    return await service.update_product_image(
        session,
        current_user,
        product_id,
        image_id,
        display_order=payload.display_order,
        is_primary=payload.is_primary,
    )


@router.delete(
    "/{image_id}",
    response_model=ProductImageDeleteResponse,
    summary="Delete a product image",
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Insufficient permissions"},
        404: {"description": "Product or image not found"},
        502: {"description": "Cloudinary upstream error"},
    },
)
async def delete_product_image(
    product_id: uuid.UUID,
    image_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_product_manager),
    service: ProductImageService = Depends(get_product_image_service),
) -> ProductImageDeleteResponse:
    """Delete a product image record and its Cloudinary asset."""
    return await service.delete_product_image(
        session,
        current_user,
        product_id,
        image_id,
    )


@standalone_router.post(
    "/upload",
    response_model=ProductImageResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload a standalone product image (returns product_image id)",
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Insufficient permissions"},
        422: {"description": "Invalid image file or parameters"},
        502: {"description": "Cloudinary upstream error"},
        503: {"description": "Cloudinary is not configured"},
    },
)
async def upload_standalone_product_image(
    file: UploadFile = File(..., description="Image file (JPEG, PNG, WebP, GIF, AVIF)"),
    display_order: int = Form(default=0, ge=0),
    is_primary: bool = Form(default=False),
    session: AsyncSession = Depends(get_session),
    _current_user: User = Depends(require_product_manager),
    service: ProductImageService = Depends(get_product_image_service),
) -> ProductImageResponse:
    """Upload an image to Cloudinary before creating a product and return its ID."""
    return await service.upload_standalone_image(
        session,
        file=file,
        display_order=display_order,
        is_primary=is_primary,
    )


@standalone_router.delete(
    "/{image_id}",
    response_model=ProductImageDeleteResponse,
    summary="Delete a staged or owned product image by ID",
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Insufficient permissions"},
        404: {"description": "Product image not found"},
        502: {"description": "Cloudinary upstream error"},
    },
)
async def delete_standalone_product_image(
    image_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_product_manager),
    service: ProductImageService = Depends(get_product_image_service),
) -> ProductImageDeleteResponse:
    """Delete an unattached staged image (or an attached image owned by caller)."""
    return await service.delete_standalone_image(session, current_user, image_id)

