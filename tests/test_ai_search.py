from collections.abc import AsyncIterator
from decimal import Decimal
import uuid

from httpx import ASGITransport, AsyncClient
import pytest
import pytest_asyncio
from sqlmodel import select

from app.core.config import settings
from app.core.database import async_session_factory, dispose_engine
from app.core.security import create_access_token, hash_password
from app.enums.marketplace import EmbeddingStatus, ListingType, ProductStatus, UserRole
from app.main import app
from app.models.category import Category
from app.models.product import Product
from app.models.user import User
from app.services.ai_provider import (
    AIProvider,
    GeminiProvider,
    OllamaProvider,
    SearchFilters,
    get_ai_provider,
)
from app.services.embedding_service import build_product_embedding_text


class FakeAIProvider(AIProvider):
    """Deterministic AIProvider test double for embeddings and structured search."""

    def __init__(
        self,
        *,
        filters_result: SearchFilters | None = None,
        embedding_map: dict[str, list[float]] | None = None,
        fail_embedding: bool = False,
    ) -> None:
        self.filters_result = filters_result
        self.embedding_map = embedding_map or {}
        self.fail_embedding = fail_embedding
        self.embedded_inputs: list[str] = []

    async def generate_embedding(self, text: str) -> list[float] | None:
        self.embedded_inputs.append(text)
        if self.fail_embedding:
            return None
        for key, vec in self.embedding_map.items():
            if key.lower() in text.lower():
                return vec
        vec = [0.0] * 768
        vec[0] = 1.0
        return vec

    async def parse_search_filters(self, query: str) -> SearchFilters | None:
        return self.filters_result


def _basis_vector(index: int, weight: float = 1.0) -> list[float]:
    vec = [0.0] * 768
    vec[index] = weight
    return vec


def test_ai_provider_factory_swaps_between_gemini_and_ollama(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify get_ai_provider() switches provider purely from AI_PROVIDER setting."""
    monkeypatch.setattr(settings, "AI_PROVIDER", "gemini")
    assert isinstance(get_ai_provider(), GeminiProvider)

    monkeypatch.setattr(settings, "AI_PROVIDER", "ollama")
    assert isinstance(get_ai_provider(), OllamaProvider)


def test_product_embedding_text_builder() -> None:
    """Verify pure product embedding text builder combines all relevant fields."""
    cat = Category(name="Home & Furniture", slug="home-furniture")
    prod = Product(
        seller_id=uuid.uuid4(),
        category_id=cat.id,
        title="Red Leather Sofa",
        description="Three-seater crimson leather sofa",
        listing_type=ListingType.FIXED_PRICE,
        price=Decimal("44999.00"),
        stock=2,
        specifications={"color": "Red", "tags": ["sofa", "leather"]},
    )
    prod.category = cat
    text = build_product_embedding_text(prod)
    assert "Title: Red Leather Sofa" in text
    assert "Category: Home & Furniture" in text
    assert "Description: Three-seater crimson leather sofa" in text
    assert "Tags: sofa, leather" in text
    assert "color: Red" in text


@pytest_asyncio.fixture
async def ai_test_context() -> AsyncIterator[dict[str, object]]:
    """Provision seller, categories, and clean teardown for AI search & embedding tests."""
    suffix = uuid.uuid4().hex[:8]
    seller = User(
        name="AI Seller",
        email=f"ai-seller-{suffix}@example.com",
        password_hash=hash_password("Pass!1234"),
        role=UserRole.SELLER,
    )
    cat_furniture = Category(
        name=f"Furniture-{suffix}",
        slug=f"furniture-{suffix}",
    )
    cat_electronics = Category(
        name=f"Electronics-{suffix}",
        slug=f"electronics-{suffix}",
    )

    async with async_session_factory() as session:
        session.add_all([seller, cat_furniture, cat_electronics])
        await session.commit()

    seller_headers = {
        "Authorization": f"Bearer {create_access_token(seller.id, seller.role.value)}"
    }

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            yield {
                "client": client,
                "seller": seller,
                "seller_headers": seller_headers,
                "cat_furniture": cat_furniture,
                "cat_electronics": cat_electronics,
            }
    finally:
        app.dependency_overrides.pop(get_ai_provider, None)
        async with async_session_factory() as cleanup:
            prods = (
                await cleanup.exec(select(Product).where(Product.seller_id == seller.id))
            ).all()
            for p in prods:
                await cleanup.delete(p)
            await cleanup.flush()
            for cid in (cat_furniture.id, cat_electronics.id):
                c = await cleanup.get(Category, cid)
                if c is not None:
                    await cleanup.delete(c)
            u = await cleanup.get(User, seller.id)
            if u is not None:
                await cleanup.delete(u)
            await cleanup.commit()
        await dispose_engine()


@pytest.mark.asyncio
async def test_product_create_and_patch_embedding_background_lifecycle(
    ai_test_context: dict[str, object],
) -> None:
    """POST generates embedding via BackgroundTask; PATCH re-embeds only on text/spec/category changes."""
    client: AsyncClient = ai_test_context["client"]  # type: ignore[assignment]
    seller_headers: dict[str, str] = ai_test_context["seller_headers"]  # type: ignore[assignment]
    cat_f: Category = ai_test_context["cat_furniture"]  # type: ignore[assignment]

    fake_ai = FakeAIProvider(
        embedding_map={
            "Initial Sofa": _basis_vector(1),
            "Updated Leather Sofa": _basis_vector(2),
        }
    )
    app.dependency_overrides[get_ai_provider] = lambda: fake_ai

    create_res = await client.post(
        "/api/v1/products",
        json={
            "title": "Initial Sofa",
            "description": "Comfortable fabric sofa",
            "category_id": str(cat_f.id),
            "listing_type": "FIXED_PRICE",
            "price": "30000.00",
            "stock": 4,
            "specifications": {"color": "Blue"},
        },
        headers=seller_headers,
    )
    assert create_res.status_code == 201, create_res.text
    product_id = uuid.UUID(create_res.json()["id"])
    assert len(fake_ai.embedded_inputs) == 1

    async with async_session_factory() as session:
        prod = await session.get(Product, product_id)
        assert prod is not None
        assert prod.embedding_status == EmbeddingStatus.COMPLETED
        assert prod.embedding is not None
        assert len(prod.embedding) == 768
        assert float(prod.embedding[1]) == pytest.approx(1.0)

    # PATCH only stock/price -> must NOT re-generate embedding
    patch_stock = await client.patch(
        f"/api/v1/products/{product_id}",
        json={"stock": 9, "price": "28000.00"},
        headers=seller_headers,
    )
    assert patch_stock.status_code == 200
    assert len(fake_ai.embedded_inputs) == 1

    # PATCH title -> MUST re-generate embedding in BackgroundTask
    patch_title = await client.patch(
        f"/api/v1/products/{product_id}",
        json={"title": "Updated Leather Sofa"},
        headers=seller_headers,
    )
    assert patch_title.status_code == 200
    assert len(fake_ai.embedded_inputs) == 2

    async with async_session_factory() as session:
        prod = await session.get(Product, product_id)
        assert prod is not None
        assert prod.embedding is not None
        assert float(prod.embedding[2]) == pytest.approx(1.0)


@pytest.mark.asyncio
async def test_ai_search_semantic_and_graceful_fallback(
    ai_test_context: dict[str, object],
) -> None:
    """Test POST /ai/search semantic ranking, shorthand price filters, and SQL fallback."""
    client: AsyncClient = ai_test_context["client"]  # type: ignore[assignment]
    seller: User = ai_test_context["seller"]  # type: ignore[assignment]
    cat_f: Category = ai_test_context["cat_furniture"]  # type: ignore[assignment]
    cat_e: Category = ai_test_context["cat_electronics"]  # type: ignore[assignment]

    sofa_under_50k = Product(
        seller_id=seller.id,
        category_id=cat_f.id,
        title="Red Leather Sofa",
        description="Crimson red genuine leather sofa for living room",
        listing_type=ListingType.FIXED_PRICE,
        price=Decimal("44000.00"),
        stock=2,
        status=ProductStatus.ACTIVE,
        embedding=_basis_vector(10),
        embedding_status=EmbeddingStatus.COMPLETED,
    )
    sofa_over_50k = Product(
        seller_id=seller.id,
        category_id=cat_f.id,
        title="Luxury Red Leather Sofa",
        description="Imported Italian leather sofa",
        listing_type=ListingType.FIXED_PRICE,
        price=Decimal("85000.00"),
        stock=1,
        status=ProductStatus.ACTIVE,
        embedding=_basis_vector(10),
        embedding_status=EmbeddingStatus.COMPLETED,
    )
    laptop = Product(
        seller_id=seller.id,
        category_id=cat_e.id,
        title="Gaming Laptop",
        description="RTX graphics laptop",
        listing_type=ListingType.FIXED_PRICE,
        price=Decimal("48000.00"),
        stock=3,
        status=ProductStatus.ACTIVE,
        embedding=_basis_vector(20),
        embedding_status=EmbeddingStatus.COMPLETED,
    )

    async with async_session_factory() as session:
        session.add_all([sofa_under_50k, sofa_over_50k, laptop])
        await session.commit()

    # 1. Semantic search with structured filters (max_price=50000)
    semantic_ai = FakeAIProvider(
        filters_result=SearchFilters(
            semantic_query="red leather sofa",
            max_price=50000,
        ),
        embedding_map={"red leather sofa": _basis_vector(10)},
    )
    app.dependency_overrides[get_ai_provider] = lambda: semantic_ai

    sem_res = await client.post(
        "/ai/search",
        json={"query": "Red leather sofa under 50k"},
    )
    assert sem_res.status_code == 200, sem_res.text
    sem_body = sem_res.json()
    assert sem_body["search_mode"] == "semantic"
    assert sem_body["filters"]["max_price"] == 50000
    assert sem_body["items"][0]["title"] == "Red Leather Sofa"
    # Over 50k sofa excluded by max_price filter
    returned_titles = {item["title"] for item in sem_body["items"]}
    assert "Luxury Red Leather Sofa" not in returned_titles

    # 2. Graceful fallback when LLM and embedding fail (returns None)
    offline_ai = FakeAIProvider(filters_result=None, fail_embedding=True)
    app.dependency_overrides[get_ai_provider] = lambda: offline_ai

    fallback_res = await client.post(
        "/api/v1/ai/search",
        json={"query": "Red leather sofa"},
    )
    assert fallback_res.status_code == 200, fallback_res.text
    fb_body = fallback_res.json()
    assert fb_body["search_mode"] == "keyword_fallback"
    assert fb_body["filters"]["semantic_query"] == "Red leather sofa"
    fb_titles = {item["title"] for item in fb_body["items"]}
    assert fb_body["total"] >= 1
    assert "Red Leather Sofa" in fb_titles


@pytest.mark.asyncio
async def test_product_recommendations_semantic_and_category_fallback(
    ai_test_context: dict[str, object],
) -> None:
    """Test GET /api/v1/products/{id}/recommendations semantic ranking and category fallback."""
    client: AsyncClient = ai_test_context["client"]  # type: ignore[assignment]
    seller: User = ai_test_context["seller"]  # type: ignore[assignment]
    cat_f: Category = ai_test_context["cat_furniture"]  # type: ignore[assignment]
    cat_e: Category = ai_test_context["cat_electronics"]  # type: ignore[assignment]

    target_sofa = Product(
        seller_id=seller.id,
        category_id=cat_f.id,
        title="Target Crimson Sofa",
        description="Target sofa for similarity lookup",
        listing_type=ListingType.FIXED_PRICE,
        price=Decimal("40000.00"),
        stock=2,
        status=ProductStatus.ACTIVE,
        embedding=_basis_vector(30),
        embedding_status=EmbeddingStatus.COMPLETED,
    )
    close_sofa = Product(
        seller_id=seller.id,
        category_id=cat_f.id,
        title="Matching Velvet Sofa",
        description="Very similar vector to Target Crimson Sofa",
        listing_type=ListingType.FIXED_PRICE,
        price=Decimal("42000.00"),
        stock=3,
        status=ProductStatus.ACTIVE,
        embedding=_basis_vector(30, weight=0.9),
        embedding_status=EmbeddingStatus.COMPLETED,
    )
    far_gadget = Product(
        seller_id=seller.id,
        category_id=cat_e.id,
        title="Unrelated Gadget",
        description="Different embedding subspace",
        listing_type=ListingType.FIXED_PRICE,
        price=Decimal("15000.00"),
        stock=5,
        status=ProductStatus.ACTIVE,
        embedding=_basis_vector(31),
        embedding_status=EmbeddingStatus.COMPLETED,
    )
    draft_sofa = Product(
        seller_id=seller.id,
        category_id=cat_f.id,
        title="Hidden Draft Sofa",
        description="Must not appear in public recommendations",
        listing_type=ListingType.FIXED_PRICE,
        price=Decimal("39000.00"),
        stock=1,
        status=ProductStatus.DRAFT,
        embedding=_basis_vector(30),
        embedding_status=EmbeddingStatus.COMPLETED,
    )
    unembedded_sofa = Product(
        seller_id=seller.id,
        category_id=cat_f.id,
        title="Unembedded Oak Sofa",
        description="Has NULL embedding; uses category fallback",
        listing_type=ListingType.FIXED_PRICE,
        price=Decimal("35000.00"),
        stock=2,
        status=ProductStatus.ACTIVE,
        embedding=None,
        embedding_status=EmbeddingStatus.PENDING,
    )

    async with async_session_factory() as session:
        session.add_all(
            [target_sofa, close_sofa, far_gadget, draft_sofa, unembedded_sofa]
        )
        await session.commit()

    # 1. Semantic recommendations for embedded target
    sem_res = await client.get(
        f"/api/v1/products/{target_sofa.id}/recommendations",
        params={"limit": 5},
    )
    assert sem_res.status_code == 200, sem_res.text
    sem_body = sem_res.json()
    assert sem_body["product_id"] == str(target_sofa.id)
    assert sem_body["recommendation_mode"] == "semantic"
    rec_titles = [item["title"] for item in sem_body["items"]]
    assert rec_titles[0] == "Matching Velvet Sofa"
    assert "Target Crimson Sofa" not in rec_titles
    assert "Hidden Draft Sofa" not in rec_titles

    # 2. Category fallback when target has NULL embedding
    fb_res = await client.get(
        f"/api/v1/products/{unembedded_sofa.id}/recommendations",
        params={"limit": 5},
    )
    assert fb_res.status_code == 200, fb_res.text
    fb_body = fb_res.json()
    assert fb_body["recommendation_mode"] == "category_fallback"
    fb_titles = {item["title"] for item in fb_body["items"]}
    assert "Target Crimson Sofa" in fb_titles
    assert "Unembedded Oak Sofa" not in fb_titles

    # 3. Missing product -> 404
    assert (
        await client.get(f"/api/v1/products/{uuid.uuid4()}/recommendations")
    ).status_code == 404

