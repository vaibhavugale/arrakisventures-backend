from datetime import timedelta
from decimal import Decimal
import uuid

import pytest
import pytest_asyncio

from app.core.database import async_session_factory, dispose_engine
from app.enums.marketplace import (
    EmbeddingStatus,
    IngestionOperation,
    IngestionStatus,
    ListingType,
    ProductStatus,
    UserRole,
)
from app.models.base import utc_now
from app.models.category import Category
from app.models.ingestion_job import IngestionJob
from app.models.product import Product
from app.models.user import User
from app.workers.embedding_worker import (
    process_embedding_batch,
    recover_stuck_jobs,
)


class _FailingProvider:
    async def generate_embedding(self, text: str) -> list[float] | None:
        raise RuntimeError("Gemini quota exceeded")


class _SuccessProvider:
    async def generate_embedding(self, text: str) -> list[float] | None:
        return [0.1] * 768


@pytest_asyncio.fixture
async def worker_job() -> tuple[Product, IngestionJob]:
    """Create an isolated product and PENDING IngestionJob for worker tests."""
    suffix = uuid.uuid4().hex[:8]
    async with async_session_factory() as session:
        seller = User(
            name="Worker Seller",
            email=f"worker-seller-{suffix}@example.com",
            password_hash="hashed",
            role=UserRole.SELLER,
        )
        category = Category(
            name=f"Worker Cat {suffix}",
            slug=f"worker-cat-{suffix}",
        )
        session.add(seller)
        session.add(category)
        await session.flush()

        product = Product(
            seller_id=seller.id,
            category_id=category.id,
            title=f"Retry Queue Product {suffix}",
            description="Testing PostgreSQL-backed IngestionJob retry queue",
            listing_type=ListingType.FIXED_PRICE,
            price=Decimal("99.00"),
            stock=5,
            status=ProductStatus.ACTIVE,
            embedding_status=EmbeddingStatus.PENDING,
            embedding_attempts=0,
            next_retry_at=utc_now(),
            embedding_error=None,
        )
        session.add(product)
        await session.flush()

        job = IngestionJob(
            product_id=product.id,
            operation=IngestionOperation.CREATE,
            status=IngestionStatus.PENDING,
        )
        session.add(job)
        await session.commit()
        await session.refresh(product)
        await session.refresh(job)

    try:
        yield product, job
    finally:
        async with async_session_factory() as session:
            db_job = await session.get(IngestionJob, job.id)
            if db_job is not None:
                await session.delete(db_job)
            db_prod = await session.get(Product, product.id)
            if db_prod is not None:
                await session.delete(db_prod)
            db_cat = await session.get(Category, category.id)
            if db_cat is not None:
                await session.delete(db_cat)
            db_user = await session.get(User, seller.id)
            if db_user is not None:
                await session.delete(db_user)
            await session.commit()
        await dispose_engine()


@pytest.mark.asyncio
async def test_ingestion_job_retry_and_max_attempts_failure(
    worker_job: tuple[Product, IngestionJob],
) -> None:
    """Failures increment IngestionJob.attempts and mark FAILED at max_attempts."""
    product, job = worker_job
    failing = _FailingProvider()

    # Attempt 1 -> PENDING
    await process_embedding_batch(ai_provider=failing, limit=20)
    async with async_session_factory() as session:
        j = await session.get(IngestionJob, job.id)
        p = await session.get(Product, product.id)
        assert j is not None and p is not None
        assert j.status == IngestionStatus.PENDING
        assert j.attempts == 1
        assert j.error_message is not None
        assert p.embedding_attempts == 1
        assert p.embedding_status == EmbeddingStatus.PENDING

        # Fast-forward to max_attempts - 1
        j.attempts = j.max_attempts - 1
        session.add(j)
        await session.commit()

    await process_embedding_batch(ai_provider=failing, limit=20)
    async with async_session_factory() as session:
        j = await session.get(IngestionJob, job.id)
        p = await session.get(Product, product.id)
        assert j is not None and p is not None
        assert j.attempts == j.max_attempts
        assert j.status == IngestionStatus.FAILED
        assert p.embedding_status == EmbeddingStatus.FAILED


@pytest.mark.asyncio
async def test_ingestion_job_success_and_stuck_recovery(
    worker_job: tuple[Product, IngestionJob],
) -> None:
    """Stuck PROCESSING jobs are recovered and successful embedding marks COMPLETED."""
    product, job = worker_job
    async with async_session_factory() as session:
        j = await session.get(IngestionJob, job.id)
        assert j is not None
        j.status = IngestionStatus.PROCESSING
        j.updated_at = utc_now() - timedelta(minutes=6)
        session.add(j)
        await session.commit()

        recovered = await recover_stuck_jobs(session)
        await session.commit()
        assert recovered >= 1

    await process_embedding_batch(ai_provider=_SuccessProvider(), limit=100)
    async with async_session_factory() as session:
        j = await session.get(IngestionJob, job.id)
        p = await session.get(Product, product.id)
        assert j is not None and p is not None
        assert j.status == IngestionStatus.COMPLETED
        assert j.error_message is None
        assert p.embedding_status == EmbeddingStatus.COMPLETED
        assert p.embedding_error is None
        assert p.embedding is not None and len(p.embedding) == 768
