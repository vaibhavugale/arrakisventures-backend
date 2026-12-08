import asyncio
from datetime import timedelta
import hashlib
import logging

from sqlalchemy import delete, update
from sqlalchemy.orm import selectinload
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.config import settings
from app.core.database import async_session_factory
from app.enums.marketplace import EmbeddingStatus, IngestionOperation, IngestionStatus
from app.models.base import utc_now
from app.models.ingestion_job import IngestionJob
from app.models.product import Product
from app.models.product_embedding import ProductEmbedding
from app.services.ai_provider import AIProvider, get_ai_provider
from app.services.embedding_service import build_product_embedding_text

logger = logging.getLogger(__name__)

POLL_INTERVAL_SECONDS = 5
BATCH_SIZE = 5
STUCK_PROCESSING_MINUTES = 5


async def recover_stuck_jobs(session: AsyncSession) -> int:
    """Reset ingestion jobs stuck in PROCESSING for > 5 minutes back to PENDING."""
    now = utc_now()
    cutoff = now - timedelta(minutes=STUCK_PROCESSING_MINUTES)
    stmt = (
        update(IngestionJob)
        .where(
            IngestionJob.status == IngestionStatus.PROCESSING,  # type: ignore[arg-type]
            IngestionJob.updated_at < cutoff,  # type: ignore[arg-type]
        )
        .values(
            status=IngestionStatus.PENDING,
            updated_at=now,
        )
    )
    result = await session.exec(stmt)  # type: ignore[call-overload]
    return int(result.rowcount or 0)


async def claim_due_jobs(
    session: AsyncSession,
    *,
    limit: int = BATCH_SIZE,
) -> list[IngestionJob]:
    """Claim up to `limit` PENDING ingestion jobs using FOR UPDATE SKIP LOCKED."""
    now = utc_now()
    stmt = (
        select(IngestionJob)
        .where(IngestionJob.status == IngestionStatus.PENDING)
        .order_by(IngestionJob.created_at.asc())  # type: ignore[attr-defined]
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    jobs = list((await session.exec(stmt)).all())
    for job in jobs:
        job.status = IngestionStatus.PROCESSING
        job.updated_at = now
        session.add(job)
    return jobs


async def process_embedding_batch(
    ai_provider: AIProvider | None = None,
    *,
    limit: int = BATCH_SIZE,
) -> int:
    """Recover stuck jobs, claim due IngestionJobs, and process product embeddings."""
    provider = ai_provider or get_ai_provider()

    async with async_session_factory() as session:
        recovered = await recover_stuck_jobs(session)
        if recovered:
            logger.warning("Recovered %d stuck ingestion job(s).", recovered)

        claimed = await claim_due_jobs(session, limit=limit)
        await session.commit()

        if not claimed:
            return 0

        claimed_items = [(job.id, job.product_id, job.operation) for job in claimed]

    for job_id, product_id, operation in claimed_items:
        async with async_session_factory() as session:
            job = await session.get(IngestionJob, job_id)
            stmt = (
                select(Product)
                .where(Product.id == product_id)
                .options(selectinload(Product.category))
            )
            product = (await session.exec(stmt)).first()
            if job is None:
                continue
            if product is None:
                job.status = IngestionStatus.FAILED
                job.error_message = "Product not found"
                job.processed_at = utc_now()
                session.add(job)
                await session.commit()
                continue

            if operation == IngestionOperation.DELETE or product.is_deleted:
                now = utc_now()
                await session.exec(
                    delete(ProductEmbedding).where(
                        ProductEmbedding.product_id == product.id  # type: ignore[arg-type]
                    )
                )
                product.embedding = None
                product.embedding_status = EmbeddingStatus.COMPLETED
                product.embedding_error = None
                product.embedding_updated_at = now
                job.status = IngestionStatus.COMPLETED
                job.error_message = None
                job.processed_at = now
                job.updated_at = now
                session.add(product)
                session.add(job)
                await session.commit()
                continue

            text = build_product_embedding_text(product)

        error_message: str | None = None
        vector: list[float] | None = None
        try:
            vector = await provider.generate_embedding(text)
            if vector is None:
                error_message = "AIProvider.generate_embedding returned None"
        except Exception as exc:  # noqa: BLE001
            error_message = f"{type(exc).__name__}: {exc}"

        async with async_session_factory() as session:
            job = await session.get(IngestionJob, job_id)
            product = await session.get(Product, product_id)
            if job is None or product is None:
                continue

            now = utc_now()
            if vector is not None:
                model_name = (
                    settings.GEMINI_EMBEDDING_MODEL
                    if settings.AI_PROVIDER == "gemini"
                    else settings.OLLAMA_EMBEDDING_MODEL
                )
                content_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
                await session.exec(
                    delete(ProductEmbedding).where(
                        ProductEmbedding.product_id == product.id,  # type: ignore[arg-type]
                        ProductEmbedding.embedding_version == product.embedding_version,  # type: ignore[arg-type]
                    )
                )
                session.add(
                    ProductEmbedding(
                        product_id=product.id,
                        chunk_index=0,
                        chunk_text=text,
                        embedding=vector,
                        content_hash=content_hash,
                        embedding_model=model_name,
                        embedding_version=product.embedding_version,
                    )
                )
                product.embedding = vector
                product.embedding_status = EmbeddingStatus.COMPLETED
                product.embedding_error = None
                product.embedding_updated_at = now

                job.status = IngestionStatus.COMPLETED
                job.error_message = None
                job.processed_at = now
            else:
                job.attempts += 1
                job.error_message = (error_message or "Unknown embedding error")[:1000]
                product.embedding_attempts = job.attempts
                product.embedding_error = job.error_message

                if job.attempts < job.max_attempts:
                    backoff_seconds = (2**job.attempts) * 10
                    job.status = IngestionStatus.PENDING
                    product.embedding_status = EmbeddingStatus.PENDING
                    product.next_retry_at = now + timedelta(seconds=backoff_seconds)
                else:
                    job.status = IngestionStatus.FAILED
                    job.processed_at = now
                    product.embedding_status = EmbeddingStatus.FAILED
                logger.warning(
                    "Ingestion job %s failed for product %s (attempt %d/%d): %s",
                    job_id,
                    product_id,
                    job.attempts,
                    job.max_attempts,
                    job.error_message,
                )

            product.updated_at = now
            job.updated_at = now
            session.add(product)
            session.add(job)
            await session.commit()

    return len(claimed_items)


async def run_embedding_worker(stop_event: asyncio.Event) -> None:
    """Background polling loop for the PostgreSQL-backed ingestion_jobs queue."""
    logger.info("Starting embedding retry worker (poll=%ds).", POLL_INTERVAL_SECONDS)
    while not stop_event.is_set():
        try:
            await process_embedding_batch()
        except asyncio.CancelledError:
            break
        except Exception:  # noqa: BLE001
            logger.exception("Unexpected error in embedding retry worker loop.")

        try:
            await asyncio.wait_for(stop_event.wait(), timeout=POLL_INTERVAL_SECONDS)
        except TimeoutError:
            continue
    logger.info("Embedding retry worker stopped.")
