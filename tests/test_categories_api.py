from collections.abc import AsyncIterator
import uuid

from httpx import ASGITransport, AsyncClient
import pytest
import pytest_asyncio

from app.core.database import async_session_factory, dispose_engine
from app.core.security import create_access_token, hash_password
from app.enums.marketplace import ListingType, UserRole
from app.main import app
from app.models.category import Category
from app.models.product import Product
from app.models.user import User


@pytest_asyncio.fixture
async def category_api_context() -> AsyncIterator[dict[str, object]]:
    """Provision SUPER_ADMIN, SELLER, BUYER users and tracked cleanup."""
    suffix = uuid.uuid4().hex[:8]
    super_admin = User(
        name="Cat Super Admin",
        email=f"cat-admin-{suffix}@example.com",
        password_hash=hash_password("Pass!12345"),
        role=UserRole.SUPER_ADMIN,
    )
    seller = User(
        name="Cat Seller",
        email=f"cat-seller-{suffix}@example.com",
        password_hash=hash_password("Pass!12345"),
        role=UserRole.SELLER,
    )
    buyer = User(
        name="Cat Buyer",
        email=f"cat-buyer-{suffix}@example.com",
        password_hash=hash_password("Pass!12345"),
        role=UserRole.BUYER,
    )
    created_category_ids: list[uuid.UUID] = []

    async with async_session_factory() as session:
        session.add_all([super_admin, seller, buyer])
        await session.commit()

    admin_headers = {
        "Authorization": f"Bearer {create_access_token(super_admin.id, super_admin.role.value)}"
    }
    seller_headers = {
        "Authorization": f"Bearer {create_access_token(seller.id, seller.role.value)}"
    }
    buyer_headers = {
        "Authorization": f"Bearer {create_access_token(buyer.id, buyer.role.value)}"
    }

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            yield {
                "client": client,
                "super_admin": super_admin,
                "admin_headers": admin_headers,
                "seller_headers": seller_headers,
                "buyer_headers": buyer_headers,
                "suffix": suffix,
                "created_category_ids": created_category_ids,
            }
    finally:
        async with async_session_factory() as cleanup:
            for cid in created_category_ids:
                cat = await cleanup.get(Category, cid)
                if cat is not None:
                    await cleanup.delete(cat)
            for uid in (super_admin.id, seller.id, buyer.id):
                usr = await cleanup.get(User, uid)
                if usr is not None:
                    await cleanup.delete(usr)
            await cleanup.commit()
        await dispose_engine()


@pytest.mark.asyncio
async def test_category_crud_and_permissions(
    category_api_context: dict[str, object],
) -> None:
    """Test public category listing/get and SUPER_ADMIN-only create/update/delete."""
    client: AsyncClient = category_api_context["client"]  # type: ignore[assignment]
    super_admin: User = category_api_context["super_admin"]  # type: ignore[assignment]
    admin_headers: dict[str, str] = category_api_context["admin_headers"]  # type: ignore[assignment]
    seller_headers: dict[str, str] = category_api_context["seller_headers"]  # type: ignore[assignment]
    buyer_headers: dict[str, str] = category_api_context["buyer_headers"]  # type: ignore[assignment]
    suffix: str = category_api_context["suffix"]  # type: ignore[assignment]
    created_ids: list[uuid.UUID] = category_api_context["created_category_ids"]  # type: ignore[assignment]

    cat_name = f"Home Appliances {suffix}"
    expected_slug = f"home-appliances-{suffix}"

    # Unauthenticated, buyer, and seller cannot create categories
    assert (
        await client.post("/api/v1/categories", json={"name": cat_name})
    ).status_code == 401
    assert (
        await client.post(
            "/api/v1/categories", json={"name": cat_name}, headers=buyer_headers
        )
    ).status_code == 403
    assert (
        await client.post(
            "/api/v1/categories", json={"name": cat_name}, headers=seller_headers
        )
    ).status_code == 403

    # SUPER_ADMIN creates category with auto-generated slug -> 201
    create_res = await client.post(
        "/api/v1/categories",
        json={"name": cat_name, "description": "Kitchen and home gear"},
        headers=admin_headers,
    )
    assert create_res.status_code == 201, create_res.text
    cat = create_res.json()
    created_ids.append(uuid.UUID(cat["id"]))
    assert cat["slug"] == expected_slug

    # Duplicate name/slug -> 409
    dup_res = await client.post(
        "/api/v1/categories",
        json={"name": cat_name.lower()},
        headers=admin_headers,
    )
    assert dup_res.status_code == 409

    # Public GET list and search
    list_res = await client.get(
        "/api/v1/categories",
        params={"search": expected_slug},
    )
    assert list_res.status_code == 200
    assert list_res.json()["total"] == 1
    assert list_res.json()["items"][0]["id"] == cat["id"]

    # Public GET by ID
    get_res = await client.get(f"/api/v1/categories/{cat['id']}")
    assert get_res.status_code == 200
    assert get_res.json()["name"] == cat_name

    # Update category -> 200
    upd_res = await client.put(
        f"/api/v1/categories/{cat['id']}",
        json={"description": "Updated description"},
        headers=admin_headers,
    )
    assert upd_res.status_code == 200
    assert upd_res.json()["description"] == "Updated description"

    # Deleting a category referenced by a product returns 409
    async with async_session_factory() as session:
        prod = Product(
            seller_id=super_admin.id,
            category_id=uuid.UUID(cat["id"]),
            title="Blender",
            description="Kitchen blender",
            listing_type=ListingType.FIXED_PRICE,
            price=45,
            stock=2,
        )
        session.add(prod)
        await session.commit()
        prod_id = prod.id

    blocked_del = await client.delete(
        f"/api/v1/categories/{cat['id']}",
        headers=admin_headers,
    )
    assert blocked_del.status_code == 409

    async with async_session_factory() as session:
        loaded_prod = await session.get(Product, prod_id)
        if loaded_prod is not None:
            await session.delete(loaded_prod)
            await session.commit()

    # Now delete succeeds -> 200
    del_res = await client.delete(
        f"/api/v1/categories/{cat['id']}",
        headers=admin_headers,
    )
    assert del_res.status_code == 200
    created_ids.remove(uuid.UUID(cat["id"]))
    assert (await client.get(f"/api/v1/categories/{cat['id']}")).status_code == 404

