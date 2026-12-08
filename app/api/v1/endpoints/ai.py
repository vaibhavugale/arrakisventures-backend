from fastapi import APIRouter, Depends
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.database import get_session
from app.core.dependencies import get_optional_current_user
from app.models.user import User
from app.schemas.ai import AISearchRequest, AISearchResponse
from app.services.ai_provider import AIProvider, get_ai_provider
from app.services.ai_search_service import AISearchService

router = APIRouter()


def get_ai_search_service() -> AISearchService:
    """Provide the AISearchService instance."""
    return AISearchService()


@router.post(
    "/search",
    response_model=AISearchResponse,
    summary="Natural-language semantic product search with SQL fallback",
)
async def ai_search(
    payload: AISearchRequest,
    session: AsyncSession = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user),
    ai_provider: AIProvider = Depends(get_ai_provider),
    service: AISearchService = Depends(get_ai_search_service),
) -> AISearchResponse:
    """Parse natural-language query into filters and rank via pgvector or SQL fallback."""
    return await service.search(session, current_user, payload, ai_provider)

