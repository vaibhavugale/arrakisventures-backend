from typing import Literal
import uuid

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.product import ProductResponse


class SearchFilters(BaseModel):
    """Structured filters extracted directly by the LLM from a natural-language query."""

    semantic_query: str = Field(default="", description="Core search intent text")
    category: str | None = Field(default=None, description="Category name or slug")
    listing_type: str | None = Field(
        default=None,
        description="FIXED_PRICE, AUCTION, or AUCTION_WITH_BUY_NOW",
    )
    min_price: int | None = Field(default=None, ge=0, description="Minimum INR price")
    max_price: int | None = Field(default=None, ge=0, description="Maximum INR price")
    sort_by: str | None = Field(
        default=None,
        description="newest, price, price_asc, price_desc, or ending_soon",
    )


class AISearchRequest(BaseModel):
    """Natural-language product search request."""

    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=500)
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)

    @field_validator("query")
    @classmethod
    def validate_query(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("query cannot be empty or whitespace.")
        return cleaned


class AISearchResponse(BaseModel):
    """Natural-language search results with parsed filters and search mode."""

    query: str
    filters: SearchFilters
    search_mode: Literal["semantic", "keyword_fallback"]
    items: list[ProductResponse]
    total: int
    page: int
    page_size: int
    total_pages: int


class RecommendationResponse(BaseModel):
    """Similar-product recommendations using pgvector or category fallback."""

    product_id: uuid.UUID
    recommendation_mode: Literal["semantic", "category_fallback"]
    items: list[ProductResponse]
