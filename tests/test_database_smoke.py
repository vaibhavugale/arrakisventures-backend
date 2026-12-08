from datetime import datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import uuid

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload
from sqlmodel import select

from app.core.config import settings
from app.core.database import async_session_factory, dispose_engine
from app.enums import (
    EmbeddingStatus,
    IngestionOperation,
    IngestionStatus,
    ListingType,
    ProductStatus,
    UserRole,
)
from app.main import app
from app.models import (
    Category,
    IngestionJob,
    Product,
    ProductEmbedding,
    ProductImage,
    User,
)


@pytest.mark.asyncio
async def test_app_lifespan_starts_and_stops() -> None:
    """Verify FastAPI lifespan connects to PostgreSQL on startup and disposes cleanly."""
    async with app.router.lifespan_context(app):
        assert app.title == settings.APP_NAME


@pytest.mark.asyncio
async def test_product_and_embeddings_smoke_test() -> None:
    """Insert and retrieve a product with images, embeddings, and an ingestion job."""
    suffix = uuid.uuid4().hex[:8]
    user_id = uuid.uuid4()
    category_id = uuid.uuid4()
    product_id = uuid.uuid4()

    try:
        async with async_session_factory() as session:
            seller = User(
                id=user_id,
                name="Test Seller",
                email=f"seller-{suffix}@example.com",
                password_hash="hashed-password-placeholder",
                role=UserRole.SELLER,
            )
            category = Category(
                id=category_id,
                name=f"Electronics {suffix}",
                slug=f"electronics-{suffix}",
                description="Electronic devices and accessories",
            )
            product = Product(
                id=product_id,
                seller_id=user_id,
                category_id=category_id,
                title="Vintage Mechanical Keyboard",
                description="Tactile switches with anodized aluminum chassis.",
                listing_type=ListingType.AUCTION_WITH_BUY_NOW,
                starting_price=Decimal("100.00"),
                buy_now_price=Decimal("250.00"),
                min_bid_increment=Decimal("10.00"),
                auction_start_time=datetime.now(timezone.utc),
                auction_end_time=datetime.now(timezone.utc) + timedelta(days=2),
                stock=1,
                specifications={"brand": "KeyMaster", "layout": "75%"},
                status=ProductStatus.ACTIVE,
                embedding_status=EmbeddingStatus.COMPLETED,
                embedding_version=1,
            )
            image = ProductImage(
                product_id=product_id,
                image_url="https://example.com/images/keyboard-1.jpg",
                display_order=0,
                is_primary=True,
            )

            chunk_text = "Vintage Mechanical Keyboard - Tactile switches 75% aluminum"
            vector_values = [0.01] * settings.EMBEDDING_DIMENSIONS
            embedding = ProductEmbedding(
                product_id=product_id,
                chunk_index=0,
                chunk_text=chunk_text,
                embedding=vector_values,
                content_hash=hashlib.sha256(chunk_text.encode("utf-8")).hexdigest(),
                embedding_model="text-embedding-3-small",
                embedding_version=1,
            )
            job = IngestionJob(
                product_id=product_id,
                operation=IngestionOperation.CREATE,
                status=IngestionStatus.COMPLETED,
                attempts=1,
            )

            session.add_all([seller, category, product, image, embedding, job])
            await session.commit()

        async with async_session_factory() as session:
            stmt = (
                select(Product)
                .where(Product.id == product_id)
                .options(
                    selectinload(Product.seller),
                    selectinload(Product.category),
                    selectinload(Product.images),
                    selectinload(Product.embeddings),
                    selectinload(Product.ingestion_jobs),
                )
            )
            loaded = (await session.exec(stmt)).one()

            assert loaded.title == "Vintage Mechanical Keyboard"
            assert loaded.seller.id == user_id
            assert loaded.category.id == category_id
            assert len(loaded.images) == 1
            assert loaded.images[0].is_primary is True
            assert len(loaded.embeddings) == 1
            assert len(loaded.embeddings[0].embedding) == settings.EMBEDDING_DIMENSIONS
            assert len(loaded.ingestion_jobs) == 1
            assert loaded.ingestion_jobs[0].operation == IngestionOperation.CREATE

            # Verify pgvector cosine distance query works
            query_vector = [0.01] * settings.EMBEDDING_DIMENSIONS
            distance_stmt = select(
                ProductEmbedding.id,
                ProductEmbedding.embedding.cosine_distance(query_vector).label("distance"),
            ).where(ProductEmbedding.product_id == product_id)
            row = (await session.exec(distance_stmt)).one()
            assert row.distance == pytest.approx(0.0, abs=1e-5)
    finally:
        async with async_session_factory() as cleanup:
            jobs = (
                await cleanup.exec(
                    select(IngestionJob).where(IngestionJob.product_id == product_id)
                )
            ).all()
            for item in jobs:
                await cleanup.delete(item)
            await cleanup.flush()

            loaded_product = await cleanup.get(Product, product_id)
            if loaded_product is not None:
                await cleanup.delete(loaded_product)
            await cleanup.flush()

            loaded_category = await cleanup.get(Category, category_id)
            if loaded_category is not None:
                await cleanup.delete(loaded_category)
            loaded_user = await cleanup.get(User, user_id)
            if loaded_user is not None:
                await cleanup.delete(loaded_user)
            await cleanup.commit()
        await dispose_engine()


@pytest.mark.asyncio
async def test_product_database_constraints_enforced() -> None:
    """Verify PostgreSQL check constraints reject invalid stock and pricing."""
    suffix = uuid.uuid4().hex[:8]
    user_id = uuid.uuid4()
    category_id = uuid.uuid4()

    try:
        async with async_session_factory() as session:
            session.add(
                User(
                    id=user_id,
                    name="Constraint User",
                    email=f"constraint-{suffix}@example.com",
                    password_hash="hashed",
                )
            )
            session.add(
                Category(
                    id=category_id,
                    name=f"Constraint Cat {suffix}",
                    slug=f"constraint-cat-{suffix}",
                )
            )
            await session.commit()

        # Negative stock must fail
        async with async_session_factory() as session:
            session.add(
                Product(
                    seller_id=user_id,
                    category_id=category_id,
                    title="Invalid Stock Product",
                    description="Should fail stock check constraint.",
                    listing_type=ListingType.FIXED_PRICE,
                    price=Decimal("25.00"),
                    stock=-1,
                )
            )
            with pytest.raises(IntegrityError):
                await session.commit()
            await session.rollback()

        # Invalid FIXED_PRICE with auction fields must fail
        async with async_session_factory() as session:
            session.add(
                Product(
                    seller_id=user_id,
                    category_id=category_id,
                    title="Invalid Pricing Product",
                    description="Should fail listing type pricing constraint.",
                    listing_type=ListingType.FIXED_PRICE,
                    price=Decimal("25.00"),
                    starting_price=Decimal("10.00"),
                    stock=5,
                )
            )
            with pytest.raises(IntegrityError):
                await session.commit()
            await session.rollback()
    finally:
        async with async_session_factory() as cleanup:
            loaded_category = await cleanup.get(Category, category_id)
            if loaded_category is not None:
                await cleanup.delete(loaded_category)
            loaded_user = await cleanup.get(User, user_id)
            if loaded_user is not None:
                await cleanup.delete(loaded_user)
            await cleanup.commit()
        await dispose_engine()

