import logging
from typing import Any
import uuid

from sqlalchemy.orm import selectinload
from sqlmodel import select

from app.core.database import async_session_factory
from app.enums.marketplace import EmbeddingStatus
from app.models.base import utc_now
from app.models.product import Product
from app.services.ai_provider import AIProvider, get_ai_provider

logger = logging.getLogger(__name__)


def _format_tags(raw_tags: Any) -> str:
    if isinstance(raw_tags, (list, tuple, set)):
        return ", ".join(str(tag).strip() for tag in raw_tags if str(tag).strip())
    if isinstance(raw_tags, str):
        return raw_tags.strip()
    return ""


def _format_specs(specifications: dict[str, Any] | None) -> str:
    if not specifications:
        return ""
    parts: list[str] = []
    for key, value in specifications.items():
        if key == "tags":
            continue
        if value is not None and str(value).strip():
            parts.append(f"{key}: {value}")
    return "; ".join(parts)


def build_product_embedding_text(
    product: Product,
    *,
    category_name: str | None = None,
) -> str:
    """Build deterministic text combining title, category, description, tags, and specs."""
    resolved_category = category_name
    if resolved_category is None and "category" in product.__dict__ and product.category is not None:
        resolved_category = product.category.name

    specs_dict = product.specifications or {}
    raw_tags = getattr(product, "tags", None) or specs_dict.get("tags")
    tags_text = _format_tags(raw_tags)
    specs_text = _format_specs(specs_dict)

    lines = [f"Title: {product.title.strip()}"]
    if resolved_category:
        lines.append(f"Category: {resolved_category.strip()}")
    if product.description:
        lines.append(f"Description: {product.description.strip()}")
    if tags_text:
        lines.append(f"Tags: {tags_text}")
    if specs_text:
        lines.append(f"Specs: {specs_text}")
    return "\n".join(lines)


async def refresh_product_embedding(
    product_id: uuid.UUID,
    ai_provider: AIProvider | None = None,
) -> None:
    """Background task that computes and persists Product.embedding in PostgreSQL."""
    provider = ai_provider or get_ai_provider()

    async with async_session_factory() as session:
        stmt = (
            select(Product)
            .where(Product.id == product_id, Product.is_deleted.is_(False))  # type: ignore[attr-defined]
            .options(selectinload(Product.category))
        )
        product = (await session.exec(stmt)).first()
        if product is None:
            return

        text = build_product_embedding_text(product)
        vector = await provider.generate_embedding(text)
        if vector is not None:
            product.embedding = vector
            product.embedding_status = EmbeddingStatus.COMPLETED
            product.embedding_updated_at = utc_now()
        else:
            product.embedding_status = EmbeddingStatus.FAILED
            logger.warning(
                "Could not generate embedding for product %s; leaving existing vector intact.",
                product_id,
            )

        session.add(product)
        await session.commit()

