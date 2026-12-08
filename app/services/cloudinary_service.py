import asyncio
import re
from urllib.parse import urlparse
import uuid

import cloudinary
import cloudinary.uploader
from fastapi import HTTPException, UploadFile, status

from app.core.config import settings

ALLOWED_IMAGE_CONTENT_TYPES: frozenset[str] = frozenset(
    {
        "image/jpeg",
        "image/png",
        "image/webp",
        "image/gif",
        "image/avif",
    }
)
MAX_IMAGE_SIZE_BYTES = 10 * 1024 * 1024  # 10 MB
_CLOUDINARY_UPLOAD_PATH_RE = re.compile(r"/image/upload/(?:v\d+/)?(.+?)(?:\.[^./]+)?$")


class CloudinaryService:
    """Cloudinary image upload and deletion provider."""

    def _ensure_configured(self) -> None:
        if not settings.is_cloudinary_configured:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=(
                    "Cloudinary is not configured. Set CLOUDINARY_CLOUD_NAME, "
                    "CLOUDINARY_API_KEY, and CLOUDINARY_API_SECRET."
                ),
            )
        cloudinary.config(
            cloud_name=settings.CLOUDINARY_CLOUD_NAME,
            api_key=settings.CLOUDINARY_API_KEY,
            api_secret=settings.CLOUDINARY_API_SECRET,
            secure=True,
        )

    async def validate_and_read_upload(self, file: UploadFile) -> bytes:
        """Validate uploaded image MIME type and size, returning raw bytes."""
        if file.content_type not in ALLOWED_IMAGE_CONTENT_TYPES:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    "Unsupported image type. Allowed types: "
                    f"{', '.join(sorted(ALLOWED_IMAGE_CONTENT_TYPES))}."
                ),
            )

        data = await file.read()
        if not data:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Uploaded image file is empty.",
            )
        if len(data) > MAX_IMAGE_SIZE_BYTES:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Image exceeds maximum allowed size of {MAX_IMAGE_SIZE_BYTES // (1024 * 1024)} MB.",
            )
        return data

    async def upload_image(
        self,
        file_bytes: bytes,
        *,
        product_id: uuid.UUID | None = None,
        image_id: uuid.UUID,
    ) -> str:
        """Upload image bytes to Cloudinary and return the HTTPS secure_url."""
        self._ensure_configured()
        subfolder = str(product_id) if product_id is not None else "staged"
        folder = f"{settings.CLOUDINARY_UPLOAD_FOLDER.strip('/')}/{subfolder}"

        try:
            result = await asyncio.to_thread(
                cloudinary.uploader.upload,
                file_bytes,
                folder=folder,
                public_id=str(image_id),
                resource_type="image",
                overwrite=True,
            )
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Failed to upload image to Cloudinary.",
            ) from exc

        secure_url = result.get("secure_url")
        if not isinstance(secure_url, str) or not secure_url:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Cloudinary upload did not return a secure URL.",
            )
        return secure_url

    async def delete_image_by_url(self, image_url: str) -> None:
        """Delete a Cloudinary-hosted image derived from its URL if applicable."""
        public_id = self.extract_public_id(image_url)
        if public_id is None or not settings.is_cloudinary_configured:
            return

        self._ensure_configured()
        try:
            await asyncio.to_thread(
                cloudinary.uploader.destroy,
                public_id,
                resource_type="image",
                invalidate=True,
            )
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Failed to delete image from Cloudinary.",
            ) from exc

    @staticmethod
    def extract_public_id(image_url: str) -> str | None:
        """Extract the Cloudinary public_id from a res.cloudinary.com URL."""
        parsed = urlparse(image_url)
        if "res.cloudinary.com" not in parsed.netloc:
            return None

        match = _CLOUDINARY_UPLOAD_PATH_RE.search(parsed.path)
        if not match:
            return None
        return match.group(1)
