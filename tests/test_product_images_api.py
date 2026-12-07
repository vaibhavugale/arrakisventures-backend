from collections.abc import AsyncIterator
import uuid

from httpx import ASGITransport, AsyncClient
import pytest
import pytest_asyncio
from sqlmodel import select

from app.api.v1.endpoints.product_images import get_cloudinary_service
from app.core.config import settings
from app.core.database import async_session_factory, dispose_engine
from app.core.security import create_access_token
from app.enums.marketplace import ListingType, ProductStatus, UserRole
from app.main import app
from app.models.category import Category
from app.models.product import Product
from app.models.user import User
from app.services.cloudinary_service import CloudinaryService


class FakeCloudinaryService(CloudinaryService):
    """Test double that records uploads/deletions without calling external Cloudinary."""

    def __init__(self) -> None:
        self.uploaded: list[tuple[uuid.UUID, uuid.UUID, bytes]] = []
        self.deleted_urls: list[str] = []

    async def upload_image(
        self,
        file_bytes: bytes,
        *,
        product_id: uuid.UUID,
        image_id: uuid.UUID,
    ) -> str:
        self.uploaded.append((product_id, image_id, file_bytes))
        return (
            f"https://res.cloudinary.com/demo/image/upload/v1700000000/"
            f"marketplace/products/{product_id}/{image_id}.png"
        )

    async def delete_image_by_url(self, image_url: str) -> None:
        self.deleted_urls.append(image_url)


@pytest_asyncio.fixture
async def image_api_context() -> AsyncIterator[dict[str, object]]:
    """Provision users, category, draft product, fake Cloudinary, and AsyncClient."""
    suffix = uuid.uuid4().hex[:8]
    admin_user = User(
        name="Image Admin",
        email=f"img-admin-{suffix}@example.com",
        password_hash="hashed",
        role=UserRole.SELLER,
    )
    other_admin = User(
        name="Other Admin",
        email=f"img-other-{suffix}@example.com",
        password_hash="hashed",
        role=UserRole.SELLER,
    )
    buyer_user = User(
        name="Image Buyer",
        email=f"img-buyer-{suffix}@example.com",
        password_hash="hashed",
        role=UserRole.BUYER,
    )
    category = Category(
        name=f"Images Cat {suffix}",
        slug=f"images-cat-{suffix}",
    )

    async with async_session_factory() as session:
        session.add_all([admin_user, other_admin, buyer_user, category])
        await session.flush()

        product = Product(
            seller_id=admin_user.id,
            category_id=category.id,
            title="Camera Lens 50mm",
            description="Prime lens for testing images",
            listing_type=ListingType.FIXED_PRICE,
            price=450,
            stock=3,
            status=ProductStatus.DRAFT,
        )
        session.add(product)
        await session.commit()

    fake_cloudinary = FakeCloudinaryService()
    app.dependency_overrides[get_cloudinary_service] = lambda: fake_cloudinary

    admin_headers = {
        "Authorization": f"Bearer {create_access_token(admin_user.id, admin_user.role.value)}"
    }
    other_headers = {
        "Authorization": f"Bearer {create_access_token(other_admin.id, other_admin.role.value)}"
    }
    buyer_headers = {
        "Authorization": f"Bearer {create_access_token(buyer_user.id, buyer_user.role.value)}"
    }

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            yield {
                "client": client,
                "product": product,
                "cloudinary": fake_cloudinary,
                "admin_headers": admin_headers,
                "other_headers": other_headers,
                "buyer_headers": buyer_headers,
            }
    finally:
        app.dependency_overrides.pop(get_cloudinary_service, None)
        async with async_session_factory() as cleanup:
            products = (
                await cleanup.exec(
                    select(Product).where(Product.seller_id == admin_user.id)
                )
            ).all()
            for item in products:
                await cleanup.delete(item)
            await cleanup.flush()

            loaded_cat = await cleanup.get(Category, category.id)
            if loaded_cat is not None:
                await cleanup.delete(loaded_cat)
            for uid in (admin_user.id, other_admin.id, buyer_user.id):
                usr = await cleanup.get(User, uid)
                if usr is not None:
                    await cleanup.delete(usr)
            await cleanup.commit()
        await dispose_engine()


def test_cloudinary_extract_public_id_and_unconfigured_guard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify public_id extraction and 503 error when Cloudinary secrets are unset."""
    url = (
        "https://res.cloudinary.com/my-cloud/image/upload/v1700000000/"
        "marketplace/products/1234/abcd.webp"
    )
    assert (
        CloudinaryService.extract_public_id(url)
        == "marketplace/products/1234/abcd"
    )
    assert CloudinaryService.extract_public_id("https://cdn.example.com/a.jpg") is None

    monkeypatch.setattr(settings, "CLOUDINARY_CLOUD_NAME", "")
    monkeypatch.setattr(settings, "CLOUDINARY_API_KEY", "")
    monkeypatch.setattr(settings, "CLOUDINARY_API_SECRET", "")
    service = CloudinaryService()
    with pytest.raises(Exception) as exc_info:
        service._ensure_configured()
    assert getattr(exc_info.value, "status_code", None) == 503


@pytest.mark.asyncio
async def test_product_image_openapi_routes_registered(
    image_api_context: dict[str, object],
) -> None:
    """Verify Swagger OpenAPI schema includes product_images CRUD endpoints."""
    client: AsyncClient = image_api_context["client"]  # type: ignore[assignment]
    res = await client.get("/openapi.json")
    assert res.status_code == 200
    paths = res.json()["paths"]
    assert "/api/v1/products/{product_id}/images" in paths
    assert "/api/v1/products/{product_id}/images/{image_id}" in paths


@pytest.mark.asyncio
async def test_product_image_full_crud_lifecycle(
    image_api_context: dict[str, object],
) -> None:
    """Test upload, list, get, metadata patch, file replacement PUT, and delete."""
    client: AsyncClient = image_api_context["client"]  # type: ignore[assignment]
    product: Product = image_api_context["product"]  # type: ignore[assignment]
    fake_cloud: FakeCloudinaryService = image_api_context["cloudinary"]  # type: ignore[assignment]
    admin_headers: dict[str, str] = image_api_context["admin_headers"]  # type: ignore[assignment]
    other_headers: dict[str, str] = image_api_context["other_headers"]  # type: ignore[assignment]
    buyer_headers: dict[str, str] = image_api_context["buyer_headers"]  # type: ignore[assignment]

    base_url = f"/api/v1/products/{product.id}/images"

    # Unauthenticated & buyer rejected on upload
    unauth = await client.post(
        base_url,
        files={"file": ("photo.png", b"png-bytes", "image/png")},
    )
    assert unauth.status_code == 401

    buyer_res = await client.post(
        base_url,
        files={"file": ("photo.png", b"png-bytes", "image/png")},
        headers=buyer_headers,
    )
    assert buyer_res.status_code == 403

    # Invalid file type -> 422
    bad_type = await client.post(
        base_url,
        files={"file": ("notes.txt", b"hello", "text/plain")},
        headers=admin_headers,
    )
    assert bad_type.status_code == 422

    # Upload primary image 1
    up1 = await client.post(
        base_url,
        files={"file": ("lens-1.png", b"img-1-bytes", "image/png")},
        data={"display_order": "0", "is_primary": "true"},
        headers=admin_headers,
    )
    assert up1.status_code == 201, up1.text
    img1 = up1.json()
    assert img1["is_primary"] is True
    assert img1["display_order"] == 0
    assert "res.cloudinary.com" in img1["image_url"]

    # Upload image 2 as primary -> should automatically clear img1.is_primary
    up2 = await client.post(
        base_url,
        files={"file": ("lens-2.webp", b"img-2-bytes", "image/webp")},
        data={"display_order": "1", "is_primary": "true"},
        headers=admin_headers,
    )
    assert up2.status_code == 201, up2.text
    img2 = up2.json()
    assert img2["is_primary"] is True

    # Draft product visibility rules on list/get images
    assert (await client.get(base_url)).status_code == 404
    assert (await client.get(base_url, headers=buyer_headers)).status_code == 403
    assert (await client.get(base_url, headers=other_headers)).status_code == 403

    owner_list = await client.get(base_url, headers=admin_headers)
    assert owner_list.status_code == 200
    items = owner_list.json()
    assert len(items) == 2
    assert items[0]["id"] == img1["id"]
    assert items[0]["is_primary"] is False
    assert items[1]["id"] == img2["id"]
    assert items[1]["is_primary"] is True

    # Publish product -> public can list and get individual image
    pub = await client.put(
        f"/api/v1/products/{product.id}",
        json={"status": "ACTIVE"},
        headers=admin_headers,
    )
    assert pub.status_code == 200

    public_list = await client.get(base_url)
    assert public_list.status_code == 200
    assert len(public_list.json()) == 2

    public_one = await client.get(f"{base_url}/{img1['id']}")
    assert public_one.status_code == 200
    assert public_one.json()["id"] == img1["id"]

    # PATCH metadata to restore img1 as primary and reorder
    patch_res = await client.patch(
        f"{base_url}/{img1['id']}",
        json={"display_order": 5, "is_primary": True},
        headers=admin_headers,
    )
    assert patch_res.status_code == 200, patch_res.text
    assert patch_res.json()["is_primary"] is True
    assert patch_res.json()["display_order"] == 5

    # PUT replaces file on Cloudinary and deletes old asset
    old_img2_url = img2["image_url"]
    put_res = await client.put(
        f"{base_url}/{img2['id']}",
        files={"file": ("lens-2-new.jpg", b"new-jpg-bytes", "image/jpeg")},
        data={"display_order": "0"},
        headers=admin_headers,
    )
    assert put_res.status_code == 200, put_res.text
    assert put_res.json()["image_url"] != old_img2_url
    assert put_res.json()["display_order"] == 0
    assert old_img2_url in fake_cloud.deleted_urls

    # DELETE image removes DB row and deletes Cloudinary asset
    new_img2_url = put_res.json()["image_url"]
    del_res = await client.delete(
        f"{base_url}/{img2['id']}",
        headers=admin_headers,
    )
    assert del_res.status_code == 200
    assert del_res.json()["id"] == img2["id"]
    assert new_img2_url in fake_cloud.deleted_urls

    # Deleted image returns 404
    assert (await client.get(f"{base_url}/{img2['id']}")).status_code == 404

