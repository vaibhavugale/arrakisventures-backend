from abc import ABC, abstractmethod
import asyncio
import logging
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_google_genai import ChatGoogleGenerativeAI, GoogleGenerativeAIEmbeddings
from langchain_ollama import ChatOllama, OllamaEmbeddings

from app.core.config import settings
from app.schemas.ai import SearchFilters

logger = logging.getLogger(__name__)

_SEARCH_SYSTEM_PROMPT = (
    "You parse natural-language e-commerce marketplace search queries into structured filters.\n"
    "Rules:\n"
    "- semantic_query: core product keywords/intent without price/sort/listing words.\n"
    "- category: category name if mentioned (e.g., Electronics, Furniture, Watches), else null.\n"
    "- listing_type: one of FIXED_PRICE, AUCTION, AUCTION_WITH_BUY_NOW if implied, else null.\n"
    "- min_price and max_price: integer INR amounts. Convert Indian shorthand: "
    "'50k' -> 50000, '1.5L' or '1.5 lakh' -> 150000, '1cr' -> 10000000.\n"
    "- sort_by: one of newest, price, price_asc, price_desc, ending_soon if implied, else null."
)


class AIProvider(ABC):
    """Abstract interface for swappable LLM and embedding providers."""

    @abstractmethod
    async def generate_embedding(self, text: str) -> list[float] | None:
        """Return a 768-dim embedding vector, or None on failure/unconfigured."""

    @abstractmethod
    async def parse_search_filters(self, query: str) -> SearchFilters | None:
        """Parse a natural-language query into SearchFilters, or None on failure."""


class _BaseLangChainProvider(AIProvider):
    """Shared LangChain execution logic with timeout and graceful error handling."""

    def __init__(
        self,
        *,
        llm: Any,
        embeddings: Any,
        provider_name: str,
    ) -> None:
        self._llm = llm
        self._embeddings = embeddings
        self._provider_name = provider_name

    def _is_available(self) -> bool:
        return self._llm is not None and self._embeddings is not None

    async def generate_embedding(self, text: str) -> list[float] | None:
        cleaned = text.strip()
        if not cleaned or not self._is_available():
            return None

        try:
            vector = await asyncio.wait_for(
                self._embeddings.aembed_query(cleaned),
                timeout=settings.AI_TIMEOUT_SECONDS,
            )
        except Exception as exc:
            logger.warning(
                "%s embedding generation failed: %s",
                self._provider_name,
                exc,
            )
            return None

        if not isinstance(vector, list) or len(vector) != settings.PRODUCT_EMBEDDING_DIMENSIONS:
            logger.warning(
                "%s returned unexpected embedding dimensions: %s",
                self._provider_name,
                len(vector) if isinstance(vector, list) else type(vector).__name__,
            )
            return None

        return [float(val) for val in vector]

    async def parse_search_filters(self, query: str) -> SearchFilters | None:
        cleaned = query.strip()
        if not cleaned or not self._is_available():
            return None

        try:
            structured_llm = self._llm.with_structured_output(SearchFilters)
            result = await asyncio.wait_for(
                structured_llm.ainvoke(
                    [
                        SystemMessage(content=_SEARCH_SYSTEM_PROMPT),
                        HumanMessage(content=cleaned),
                    ]
                ),
                timeout=settings.AI_TIMEOUT_SECONDS,
            )
        except Exception as exc:
            logger.warning(
                "%s structured search parsing failed: %s",
                self._provider_name,
                exc,
            )
            return None

        if isinstance(result, SearchFilters):
            return result
        if isinstance(result, dict):
            return SearchFilters.model_validate(result)
        return None


class GeminiProvider(_BaseLangChainProvider):
    """Google Gemini provider via langchain-google-genai."""

    def __init__(self) -> None:
        if not settings.GEMINI_API_KEY:
            logger.warning("GEMINI_API_KEY is not set; Gemini AI calls will fall back.")
            super().__init__(llm=None, embeddings=None, provider_name="gemini")
            return

        llm = ChatGoogleGenerativeAI(
            model=settings.GEMINI_CHAT_MODEL,
            google_api_key=settings.GEMINI_API_KEY,
            temperature=0,
            timeout=settings.AI_TIMEOUT_SECONDS,
        )
        embeddings = GoogleGenerativeAIEmbeddings(
            model=settings.GEMINI_EMBEDDING_MODEL,
            google_api_key=settings.GEMINI_API_KEY,
            output_dimensionality=settings.PRODUCT_EMBEDDING_DIMENSIONS,
        )
        super().__init__(llm=llm, embeddings=embeddings, provider_name="gemini")


class OllamaProvider(_BaseLangChainProvider):
    """Local Ollama provider via langchain-ollama."""

    def __init__(self) -> None:
        llm = ChatOllama(
            model=settings.OLLAMA_CHAT_MODEL,
            base_url=settings.OLLAMA_BASE_URL,
            temperature=0,
        )
        embeddings = OllamaEmbeddings(
            model=settings.OLLAMA_EMBEDDING_MODEL,
            base_url=settings.OLLAMA_BASE_URL,
        )
        super().__init__(llm=llm, embeddings=embeddings, provider_name="ollama")


def get_ai_provider() -> AIProvider:
    """Factory returning the configured AIProvider (gemini or ollama)."""
    if settings.AI_PROVIDER == "ollama":
        return OllamaProvider()
    return GeminiProvider()
