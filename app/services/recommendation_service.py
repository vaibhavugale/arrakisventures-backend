from typing import Literal
import uuid

from fastapi import HTTPException, status
from sqlmodel.ext.asyncio.session import AsyncSession

from app.enums.marketplace import ProductStatus
from app.models.user import User
from app.repositories.product_repository import ProductRepository
from app.schemas.ai import RecommendationResponse
from app.schemas.product import ProductResponse


class RecommendationService:
    """Similar-product recommendations using pgvector cosine similarity with category fallback."""

    def __init__(self, repository: ProductRepository | None = None) -> None:
        self._repository = repository or ProductRepository()

    async def get_recommendations(
        self,
        session: AsyncSession,
        current_user: User | None,
        product_id: uuid.UUID,
        *,
        limit: int = 6,
    ) -> RecommendationResponse:
        """Return similar ACTIVE products for a visible target product."""
        target = await self._repository.get_product_by_id(session, product_id)
        if target is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Product not found.",
            )

        if target.status != ProductStatus.ACTIVE:
            if current_user is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Product not found.",
                )
            if target.seller_id != current_user.id:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="You do not have permission to view this product.",
                )

        mode: Literal["semantic", "category_fallback"] = "semantic"
        items = await self._repository.get_similar_by_embedding(
            session,
            target_product=target,
            limit=limit,
        )
        if not items:
            mode = "category_fallback"
            items = await self._repository.get_fallback_by_category(
                session,
                target_product=target,
                limit=limit,
            )

        return RecommendationResponse(
            product_id=target.id,
            recommendation_mode=mode,
            items=[ProductResponse.model_validate(item) for item in items],
        )

