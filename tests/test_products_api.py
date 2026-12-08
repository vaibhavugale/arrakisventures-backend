from collections.abc import AsyncIterator
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import uuid

from httpx import ASGITransport, AsyncClient
import pytest
import pytest_asyncio
from sqlmodel import select

from app.core.database import async_session_factory, dispose_engine
from app.core.security import create_access_token
from app.enums.marketplace import ListingType, ProductStatus, UserRole
from app.main import app
from app.models.category import Category
from app.models.product import Product
from app.models.user import User


@pytest_asyncio.fixture
async def api_context() -> AsyncIterator[dict[str, object]]:
    """Provision isolated users, categories, JWT headers, and an AsyncClient."""
    suffix = uuid.uuid4().hex[:8]
    admin_user = User(
        name="Admin Seller",
        email=f"admin-{suffix}@example.com",
        password_hash="hashed-admin-password",
        role=UserRole.SELLER,
    )
    other_admin_user = User(
        name="Other Seller",
        email=f"other-admin-{suffix}@example.com",
        password_hash="hashed-other-admin-password",
        role=UserRole.SELLER,
    )
    buyer_user = User(
        name="Marketplace Buyer",
        email=f"buyer-{suffix}@example.com",
        password_hash="hashed-buyer-password",
        role=UserRole.BUYER,
    )
    cat_electronics = Category(
        name=f"Electronics-{suffix}",
        slug=f"electronics-{suffix}",
        description="Gadgets and devices",
    )
    cat_collectibles = Category(
        name=f"Collectibles-{suffix}",
        slug=f"collectibles-{suffix}",
        description="Rare items",
    )

    async with async_session_factory() as session:
        session.add_all(
            [admin_user, other_admin_user, buyer_user, cat_electronics, cat_collectibles]
        )
        await session.commit()

    admin_token = create_access_token(admin_user.id, admin_user.role.value)
    other_admin_token = create_access_token(
        other_admin_user.id, other_admin_user.role.value
    )
    buyer_token = create_access_token(buyer_user.id, buyer_user.role.value)

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        yield {
            "client": client,
            "admin": admin_user,
            "other_admin": other_admin_user,
            "buyer": buyer_user,
            "cat_electronics": cat_electronics,
            "cat_collectibles": cat_collectibles,
            "admin_headers": {"Authorization": f"Bearer {admin_token}"},
            "other_admin_headers": {"Authorization": f"Bearer {other_admin_token}"},
            "buyer_headers": {"Authorization": f"Bearer {buyer_token}"},
        }

    async with async_session_factory() as cleanup:
        seller_ids = [admin_user.id, other_admin_user.id, buyer_user.id]
        products = (
            await cleanup.exec(select(Product).where(Product.seller_id.in_(seller_ids)))  # type: ignore[attr-defined]
        ).all()
        for prod in products:
            await cleanup.delete(prod)
        await cleanup.flush()

        for cat_id in (cat_electronics.id, cat_collectibles.id):
            cat = await cleanup.get(Category, cat_id)
            if cat is not None:
                await cleanup.delete(cat)
        for usr_id in seller_ids:
            usr = await cleanup.get(User, usr_id)
            if usr is not None:
                await cleanup.delete(usr)
        await cleanup.commit()
    await dispose_engine()


@pytest.mark.asyncio
async def test_openapi_docs_accessible(api_context: dict[str, object]) -> None:
    """Verify Swagger /docs and /openapi.json expose all Product CRUD routes."""
    client: AsyncClient = api_context["client"]  # type: ignore[assignment]
    docs_res = await client.get("/docs")
    assert docs_res.status_code == 200

    schema_res = await client.get("/openapi.json")
    assert schema_res.status_code == 200
    paths = schema_res.json()["paths"]
    assert "/api/v1/products" in paths
    assert "/api/v1/products/{product_id}" in paths


@pytest.mark.asyncio
async def test_create_product_success_and_auth_enforcement(
    api_context: dict[str, object],
) -> None:
    """Create FIXED_PRICE and AUCTION_WITH_BUY_NOW products and enforce auth/roles."""
    client: AsyncClient = api_context["client"]  # type: ignore[assignment]
    admin: User = api_context["admin"]  # type: ignore[assignment]
    cat: Category = api_context["cat_electronics"]  # type: ignore[assignment]
    admin_headers: dict[str, str] = api_context["admin_headers"]  # type: ignore[assignment]
    buyer_headers: dict[str, str] = api_context["buyer_headers"]  # type: ignore[assignment]

    payload = {
        "title": "Samsung Galaxy S25 Ultra",
        "description": "Flagship smartphone with titanium frame",
        "category_id": str(cat.id),
        "listing_type": "FIXED_PRICE",
        "price": "100000.00",
        "stock": 5,
        "specifications": {"storage": "512GB", "color": "Titanium Black"},
        "images": [
            {
                "image_url": "https://cdn.example.com/s25-front.jpg",
                "display_order": 0,
                "is_primary": True,
            },
            {
                "image_url": "https://cdn.example.com/s25-back.jpg",
                "display_order": 1,
                "is_primary": False,
            },
        ],
    }

    # Unauthenticated -> 401
    unauth_res = await client.post("/api/v1/products", json=payload)
    assert unauth_res.status_code == 401

    # Buyer -> 403
    buyer_res = await client.post("/api/v1/products", json=payload, headers=buyer_headers)
    assert buyer_res.status_code == 403

    # Admin -> 201
    res = await client.post("/api/v1/products", json=payload, headers=admin_headers)
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["title"] == "Samsung Galaxy S25 Ultra"
    assert body["seller_id"] == str(admin.id)
    assert body["status"] == "DRAFT"
    assert body["embedding_status"] == "PENDING"
    assert Decimal(body["price"]) == Decimal("100000.00")
    assert body["stock"] == 5
    assert len(body["images"]) == 2
    assert body["images"][0]["is_primary"] is True

    # Client-supplied seller_id must be rejected -> 422
    tampered_payload = {**payload, "seller_id": str(uuid.uuid4())}
    tampered_res = await client.post(
        "/api/v1/products", json=tampered_payload, headers=admin_headers
    )
    assert tampered_res.status_code == 422


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "invalid_overrides",
    [
        # FIXED_PRICE missing price
        {"listing_type": "FIXED_PRICE", "price": None},
        # FIXED_PRICE with auction fields
        {
            "listing_type": "FIXED_PRICE",
            "price": "100.00",
            "starting_price": "50.00",
        },
        # AUCTION missing min_bid_increment
        {"listing_type": "AUCTION", "price": None, "starting_price": "50.00"},
        # AUCTION with price set (not allowed)
        {
            "listing_type": "AUCTION",
            "price": "80.00",
            "starting_price": "100.00",
            "min_bid_increment": "5.00",
        },
        # AUCTION_WITH_BUY_NOW buy_now_price <= starting_price
        {
            "listing_type": "AUCTION_WITH_BUY_NOW",
            "price": None,
            "starting_price": "100.00",
            "buy_now_price": "100.00",
            "min_bid_increment": "10.00",
        },
        # AUCTION with stock > 1 (strictly 1 required)
        {
            "listing_type": "AUCTION",
            "price": None,
            "starting_price": "100.00",
            "min_bid_increment": "5.00",
            "stock": 2,
            "auction_start_time": datetime.now(timezone.utc).isoformat(),
            "auction_end_time": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat(),
        },
        # Negative stock
        {"listing_type": "FIXED_PRICE", "price": "100.00", "stock": -1},
        # Blank title
        {"listing_type": "FIXED_PRICE", "price": "100.00", "title": "   "},
        # Invalid image URL
        {
            "listing_type": "FIXED_PRICE",
            "price": "100.00",
            "images": [{"image_url": "not-a-valid-url", "display_order": 0}],
        },
    ],
)
async def test_create_product_invalid_listing_pricing_and_fields(
    api_context: dict[str, object],
    invalid_overrides: dict[str, object],
) -> None:
    """Reject invalid listing-type pricing combinations and invalid field values."""
    client: AsyncClient = api_context["client"]  # type: ignore[assignment]
    cat: Category = api_context["cat_electronics"]  # type: ignore[assignment]
    admin_headers: dict[str, str] = api_context["admin_headers"]  # type: ignore[assignment]

    base_payload: dict[str, object] = {
        "title": "Test Product",
        "description": "Valid description",
        "category_id": str(cat.id),
        "stock": 3,
        "specifications": {"condition": "new"},
        "images": [],
    }
    payload = {**base_payload, **invalid_overrides}
    res = await client.post("/api/v1/products", json=payload, headers=admin_headers)
    assert res.status_code == 422, res.text


@pytest.mark.asyncio
async def test_create_product_category_not_found(
    api_context: dict[str, object],
) -> None:
    """Return 404 when creating a product with a non-existent category_id."""
    client: AsyncClient = api_context["client"]  # type: ignore[assignment]
    admin_headers: dict[str, str] = api_context["admin_headers"]  # type: ignore[assignment]

    payload = {
        "title": "Missing Category Product",
        "description": "Should fail with 404",
        "category_id": str(uuid.uuid4()),
        "listing_type": "FIXED_PRICE",
        "price": "49.99",
        "stock": 2,
    }
    res = await client.post("/api/v1/products", json=payload, headers=admin_headers)
    assert res.status_code == 404


@pytest.mark.asyncio
async def test_get_product_by_id_and_visibility_rules(
    api_context: dict[str, object],
) -> None:
    """Verify product retrieval enforces ownership for DRAFT and public access for ACTIVE."""
    client: AsyncClient = api_context["client"]  # type: ignore[assignment]
    cat: Category = api_context["cat_electronics"]  # type: ignore[assignment]
    admin_headers: dict[str, str] = api_context["admin_headers"]  # type: ignore[assignment]
    other_headers: dict[str, str] = api_context["other_admin_headers"]  # type: ignore[assignment]
    buyer_headers: dict[str, str] = api_context["buyer_headers"]  # type: ignore[assignment]

    create_res = await client.post(
        "/api/v1/products",
        json={
            "title": "Noise Cancelling Headphones",
            "description": "Studio grade wireless headphones",
            "category_id": str(cat.id),
            "listing_type": "FIXED_PRICE",
            "price": "299.00",
            "stock": 10,
            "images": [
                {
                    "image_url": "https://cdn.example.com/hp.jpg",
                    "display_order": 0,
                    "is_primary": True,
                }
            ],
        },
        headers=admin_headers,
    )
    assert create_res.status_code == 201
    product_id = create_res.json()["id"]

    # Owner can view their own DRAFT
    owner_get = await client.get(f"/api/v1/products/{product_id}", headers=admin_headers)
    assert owner_get.status_code == 200

    # Other sellers and buyers cannot view another seller's DRAFT
    other_get = await client.get(f"/api/v1/products/{product_id}", headers=other_headers)
    assert other_get.status_code == 403
    buyer_get = await client.get(f"/api/v1/products/{product_id}", headers=buyer_headers)
    assert buyer_get.status_code == 403
    anon_get = await client.get(f"/api/v1/products/{product_id}")
    assert anon_get.status_code == 404

    # Publish to ACTIVE -> public and buyers can view
    pub_res = await client.put(
        f"/api/v1/products/{product_id}",
        json={"status": "ACTIVE"},
        headers=admin_headers,
    )
    assert pub_res.status_code == 200

    public_get = await client.get(f"/api/v1/products/{product_id}")
    assert public_get.status_code == 200
    assert public_get.json()["status"] == "ACTIVE"
    assert len(public_get.json()["images"]) == 1

    # Non-existent UUID -> 404
    missing_get = await client.get(f"/api/v1/products/{uuid.uuid4()}")
    assert missing_get.status_code == 404


@pytest.mark.asyncio
async def test_list_products_pagination_search_filtering_and_sorting(
    api_context: dict[str, object],
) -> None:
    """Verify pagination, keyword search, category/type/status filtering, and sorting."""
    client: AsyncClient = api_context["client"]  # type: ignore[assignment]
    cat_e: Category = api_context["cat_electronics"]  # type: ignore[assignment]
    cat_c: Category = api_context["cat_collectibles"]  # type: ignore[assignment]
    admin_headers: dict[str, str] = api_context["admin_headers"]  # type: ignore[assignment]
    other_headers: dict[str, str] = api_context["other_admin_headers"]  # type: ignore[assignment]
    buyer_headers: dict[str, str] = api_context["buyer_headers"]  # type: ignore[assignment]

    # Create 3 products for admin and 1 draft for other_admin
    specs = [
        (
            admin_headers,
            {
                "title": "Alpha Mechanical Keyboard",
                "description": "Tactile hot-swap keyboard",
                "category_id": str(cat_e.id),
                "listing_type": "FIXED_PRICE",
                "price": "150.00",
                "stock": 4,
            },
            True,
        ),
        (
            admin_headers,
            {
                "title": "Beta Vintage Camera",
                "description": "Classic rangefinder film camera",
                "category_id": str(cat_c.id),
                "listing_type": "AUCTION",
                "starting_price": "500.00",
                "min_bid_increment": "25.00",
                "stock": 1,
                "auction_start_time": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(),
                "auction_end_time": (datetime.now(timezone.utc) + timedelta(days=2)).isoformat(),
            },
            True,
        ),
        (
            admin_headers,
            {
                "title": "Gamma Admin Draft Keyboard",
                "description": "Upcoming keyboard model",
                "category_id": str(cat_e.id),
                "listing_type": "FIXED_PRICE",
                "price": "99.00",
                "stock": 2,
            },
            False,
        ),
        (
            other_headers,
            {
                "title": "Other Seller Secret Draft",
                "description": "Should never leak to other users",
                "category_id": str(cat_e.id),
                "listing_type": "FIXED_PRICE",
                "price": "75.00",
                "stock": 1,
            },
            False,
        ),
    ]

    for headers, body, publish in specs:
        res = await client.post("/api/v1/products", json=body, headers=headers)
        assert res.status_code == 201
        if publish:
            pid = res.json()["id"]
            upd = await client.put(
                f"/api/v1/products/{pid}",
                json={"status": "ACTIVE"},
                headers=headers,
            )
            assert upd.status_code == 200

    # Buyer sees only the 2 ACTIVE products (paginated)
    page1 = await client.get(
        "/api/v1/products",
        params={"page": 1, "page_size": 1, "sort_by": "price_asc"},
        headers=buyer_headers,
    )
    assert page1.status_code == 200
    p1_data = page1.json()
    assert p1_data["total"] == 2
    assert p1_data["total_pages"] == 2
    assert len(p1_data["items"]) == 1
    assert p1_data["items"][0]["title"] == "Alpha Mechanical Keyboard"

    page2 = await client.get(
        "/api/v1/products",
        params={"page": 2, "page_size": 1, "sort_by": "price_asc"},
        headers=buyer_headers,
    )
    assert page2.status_code == 200
    assert page2.json()["items"][0]["title"] == "Beta Vintage Camera"

    # Admin sees 2 ACTIVE + own 1 DRAFT = 3, and NOT other seller's draft
    admin_list = await client.get(
        "/api/v1/products",
        params={"search": "Keyboard"},
        headers=admin_headers,
    )
    assert admin_list.status_code == 200
    titles = {item["title"] for item in admin_list.json()["items"]}
    assert titles == {"Alpha Mechanical Keyboard", "Gamma Admin Draft Keyboard"}
    assert "Other Seller Secret Draft" not in titles

    # Admin filtering by status=DRAFT returns only own draft
    draft_list = await client.get(
        "/api/v1/products",
        params={"status": "DRAFT"},
        headers=admin_headers,
    )
    assert draft_list.status_code == 200
    assert [i["title"] for i in draft_list.json()["items"]] == [
        "Gamma Admin Draft Keyboard"
    ]

    # Category & listing_type filter + price_desc sort
    filtered = await client.get(
        "/api/v1/products",
        params={
            "category_id": str(cat_c.id),
            "listing_type": ListingType.AUCTION.value,
            "sort_by": "price_desc",
        },
    )
    assert filtered.status_code == 200
    assert filtered.json()["total"] == 1
    assert filtered.json()["items"][0]["title"] == "Beta Vintage Camera"

    # Filter by category_slug
    by_slug = await client.get(
        "/api/v1/products",
        params={"category_slug": cat_c.slug},
    )
    assert by_slug.status_code == 200
    assert by_slug.json()["total"] == 1
    assert by_slug.json()["items"][0]["title"] == "Beta Vintage Camera"

    # Sort by ending_soon prioritizes auction items before fixed-price items
    ending_soon = await client.get(
        "/api/v1/products",
        params={"sort_by": "ending_soon"},
        headers=buyer_headers,
    )
    assert ending_soon.status_code == 200
    ending_titles = [item["title"] for item in ending_soon.json()["items"]]
    assert ending_titles[0] == "Beta Vintage Camera"

    # Sort by price (alias for price_asc)
    by_price = await client.get(
        "/api/v1/products",
        params={"sort_by": "price"},
        headers=buyer_headers,
    )
    assert by_price.status_code == 200
    assert by_price.json()["items"][0]["title"] == "Alpha Mechanical Keyboard"


@pytest.mark.asyncio
async def test_update_product_success_images_and_immutable_fields(
    api_context: dict[str, object],
) -> None:
    """Update product fields, switch listing type, sync images, and block immutable fields."""
    client: AsyncClient = api_context["client"]  # type: ignore[assignment]
    cat_e: Category = api_context["cat_electronics"]  # type: ignore[assignment]
    cat_c: Category = api_context["cat_collectibles"]  # type: ignore[assignment]
    admin_headers: dict[str, str] = api_context["admin_headers"]  # type: ignore[assignment]
    buyer_headers: dict[str, str] = api_context["buyer_headers"]  # type: ignore[assignment]

    create_res = await client.post(
        "/api/v1/products",
        json={
            "title": "Original Watch",
            "description": "Mechanical timepiece",
            "category_id": str(cat_e.id),
            "listing_type": "FIXED_PRICE",
            "price": "400.00",
            "stock": 3,
            "specifications": {"movement": "automatic"},
            "images": [
                {
                    "image_url": "https://cdn.example.com/watch-1.jpg",
                    "display_order": 0,
                    "is_primary": True,
                },
                {
                    "image_url": "https://cdn.example.com/watch-2.jpg",
                    "display_order": 1,
                    "is_primary": False,
                },
            ],
        },
        headers=admin_headers,
    )
    assert create_res.status_code == 201
    created = create_res.json()
    product_id = created["id"]
    img1_id = created["images"][0]["id"]
    img2_id = created["images"][1]["id"]

    # Unauthorized update by buyer or another seller -> 403
    other_headers: dict[str, str] = api_context["other_admin_headers"]  # type: ignore[assignment]
    buyer_upd = await client.put(
        f"/api/v1/products/{product_id}",
        json={"title": "Hacked Title"},
        headers=buyer_headers,
    )
    assert buyer_upd.status_code == 403

    other_seller_upd = await client.put(
        f"/api/v1/products/{product_id}",
        json={"title": "Other Seller Hack"},
        headers=other_headers,
    )
    assert other_seller_upd.status_code == 403

    # Unauthenticated update -> 401
    anon_upd = await client.put(
        f"/api/v1/products/{product_id}",
        json={"title": "Anon Title"},
    )
    assert anon_upd.status_code == 401

    # Immutable fields rejected -> 422
    immutable_upd = await client.put(
        f"/api/v1/products/{product_id}",
        json={"embedding_status": "COMPLETED"},
        headers=admin_headers,
    )
    assert immutable_upd.status_code == 422

    # Valid update: change category, listing_type, pricing, status, remove img1, update img2 as primary, add img3
    upd_res = await client.put(
        f"/api/v1/products/{product_id}",
        json={
            "title": "Collector Edition Watch",
            "category_id": str(cat_c.id),
            "listing_type": "AUCTION_WITH_BUY_NOW",
            "starting_price": "350.00",
            "buy_now_price": "650.00",
            "min_bid_increment": "15.00",
            "stock": 1,
            "auction_start_time": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(),
            "auction_end_time": (datetime.now(timezone.utc) + timedelta(days=3)).isoformat(),
            "specifications": {"movement": "automatic", "limited": True},
            "status": ProductStatus.ACTIVE.value,
            "images": [
                {
                    "id": img2_id,
                    "image_url": "https://cdn.example.com/watch-2-hd.jpg",
                    "display_order": 0,
                    "is_primary": True,
                },
                {
                    "image_url": "https://cdn.example.com/watch-3.jpg",
                    "display_order": 1,
                    "is_primary": False,
                },
            ],
        },
        headers=admin_headers,
    )
    assert upd_res.status_code == 200, upd_res.text
    updated = upd_res.json()
    assert updated["title"] == "Collector Edition Watch"
    assert updated["category_id"] == str(cat_c.id)
    assert updated["listing_type"] == "AUCTION_WITH_BUY_NOW"
    assert updated["price"] is None
    assert Decimal(updated["buy_now_price"]) == Decimal("650.00")
    assert updated["status"] == "ACTIVE"
    assert updated["embedding_status"] == "PENDING"
    assert len(updated["images"]) == 2
    returned_img_ids = {img["id"] for img in updated["images"]}
    assert img1_id not in returned_img_ids
    assert img2_id in returned_img_ids
    assert updated["images"][0]["image_url"] == "https://cdn.example.com/watch-2-hd.jpg"
    assert updated["images"][0]["is_primary"] is True


@pytest.mark.asyncio
async def test_soft_delete_product_and_exclude_from_catalogue(
    api_context: dict[str, object],
) -> None:
    """Soft-delete product and verify it stays in DB while excluded from all endpoints."""
    client: AsyncClient = api_context["client"]  # type: ignore[assignment]
    cat: Category = api_context["cat_electronics"]  # type: ignore[assignment]
    admin_headers: dict[str, str] = api_context["admin_headers"]  # type: ignore[assignment]
    buyer_headers: dict[str, str] = api_context["buyer_headers"]  # type: ignore[assignment]

    create_res = await client.post(
        "/api/v1/products",
        json={
            "title": "Soft Delete Target",
            "description": "Will be soft deleted",
            "category_id": str(cat.id),
            "listing_type": "FIXED_PRICE",
            "price": "59.99",
            "stock": 7,
        },
        headers=admin_headers,
    )
    assert create_res.status_code == 201
    product_id = create_res.json()["id"]

    pub_res = await client.put(
        f"/api/v1/products/{product_id}",
        json={"status": "ACTIVE"},
        headers=admin_headers,
    )
    assert pub_res.status_code == 200

    # Buyer cannot delete -> 403
    buyer_del = await client.delete(
        f"/api/v1/products/{product_id}", headers=buyer_headers
    )
    assert buyer_del.status_code == 403

    # Admin soft-deletes -> 200
    del_res = await client.delete(
        f"/api/v1/products/{product_id}", headers=admin_headers
    )
    assert del_res.status_code == 200
    assert del_res.json()["is_deleted"] is True

    # Excluded from GET list and GET by ID
    list_res = await client.get("/api/v1/products", params={"search": "Soft Delete Target"})
    assert list_res.status_code == 200
    assert list_res.json()["total"] == 0

    get_res = await client.get(f"/api/v1/products/{product_id}", headers=admin_headers)
    assert get_res.status_code == 404

    # Record remains physically in PostgreSQL with is_deleted = True
    async with async_session_factory() as session:
        db_product = await session.get(Product, uuid.UUID(product_id))
        assert db_product is not None
        assert db_product.is_deleted is True

