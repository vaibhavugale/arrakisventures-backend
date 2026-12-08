from decimal import Decimal
import math
import re

from sqlalchemy import and_, case, func, or_
from sqlalchemy.orm import selectinload
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.enums.marketplace import ListingType, ProductStatus, UserRole
from app.models.category import Category
from app.models.product import Product
from app.models.user import User
from app.schemas.ai import AISearchRequest, AISearchResponse
from app.schemas.product import ProductResponse
from app.services.ai_provider import AIProvider
from app.schemas.ai import SearchFilters


def _escape_ilike(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class AISearchService:
    """Natural-language semantic search with automatic SQL keyword fallback."""

    async def search(
        self,
        session: AsyncSession,
        current_user: User | None,
        payload: AISearchRequest,
        ai_provider: AIProvider,
    ) -> AISearchResponse:
        """Parse query with LLM, rank via pgvector cosine similarity, or fall back to SQL ILIKE."""
        parsed = await ai_provider.parse_search_filters(payload.query)
        filters = parsed if parsed is not None else SearchFilters(semantic_query=payload.query)
        if not filters.semantic_query.strip():
            filters.semantic_query = payload.query

        base_conditions = self._build_base_conditions(current_user, filters)
        needs_category_join = bool(filters.category and filters.category.strip())

        query_vector = await ai_provider.generate_embedding(filters.semantic_query)
        use_semantic = False
        if query_vector is not None:
            has_vec_stmt = select(Product.id).where(
                *base_conditions,  # type: ignore[arg-type]
                Product.embedding.is_not(None),  # type: ignore[union-attr]
            )
            if needs_category_join:
                has_vec_stmt = has_vec_stmt.join(
                    Category, Product.category_id == Category.id
                )
            has_vec_stmt = has_vec_stmt.limit(1)
            use_semantic = (await session.exec(has_vec_stmt)).first() is not None

        if use_semantic and query_vector is not None:
            items, total = await self._run_semantic_search(
                session,
                base_conditions=base_conditions,
                needs_category_join=needs_category_join,
                query_vector=query_vector,
                sort_by=filters.sort_by,
                page=payload.page,
                page_size=payload.page_size,
            )
            search_mode = "semantic"
        else:
            items, total = await self._run_keyword_fallback(
                session,
                base_conditions=base_conditions,
                needs_category_join=needs_category_join,
                keyword_text=filters.semantic_query,
                sort_by=filters.sort_by,
                page=payload.page,
                page_size=payload.page_size,
            )
            search_mode = "keyword_fallback"

        total_pages = math.ceil(total / payload.page_size) if total > 0 else 0
        return AISearchResponse(
            query=payload.query,
            filters=filters,
            search_mode=search_mode,
            items=[ProductResponse.model_validate(item) for item in items],
            total=total,
            page=payload.page,
            page_size=payload.page_size,
            total_pages=total_pages,
        )

    @staticmethod
    def _build_base_conditions(
        current_user: User | None,
        filters: SearchFilters,
    ) -> list[object]:
        conditions: list[object] = [Product.is_deleted.is_(False)]  # type: ignore[attr-defined]

        if current_user is None or current_user.role == UserRole.BUYER:
            conditions.append(Product.status == ProductStatus.ACTIVE)
        else:
            conditions.append(
                or_(
                    Product.status == ProductStatus.ACTIVE,
                    Product.seller_id == current_user.id,
                )
            )

        if filters.category and filters.category.strip():
            cat_pattern = f"%{_escape_ilike(filters.category.strip())}%"
            conditions.append(
                or_(
                    Category.name.ilike(cat_pattern, escape="\\"),
                    Category.slug.ilike(cat_pattern, escape="\\"),
                )
            )

        if filters.listing_type:
            normalized_type = filters.listing_type.strip().upper()
            if normalized_type in {lt.value for lt in ListingType}:
                conditions.append(Product.listing_type == ListingType(normalized_type))

        effective_price = func.coalesce(Product.price, Product.starting_price)
        if filters.min_price is not None:
            conditions.append(effective_price >= Decimal(filters.min_price))
        if filters.max_price is not None:
            conditions.append(effective_price <= Decimal(filters.max_price))

        return conditions

    @staticmethod
    def _sort_clauses(sort_by: str | None) -> tuple[object, ...]:
        effective_price = func.coalesce(Product.price, Product.starting_price)
        normalized = (sort_by or "").strip().lower()
        if normalized in {"price", "price_asc"}:
            return (effective_price.asc(), Product.created_at.desc())
        if normalized == "price_desc":
            return (effective_price.desc(), Product.created_at.desc())
        if normalized == "ending_soon":
            is_auction_rank = case(
                (
                    Product.listing_type.in_(  # type: ignore[attr-defined]
                        [ListingType.AUCTION, ListingType.AUCTION_WITH_BUY_NOW]
                    ),
                    0,
                ),
                else_=1,
            )
            return (is_auction_rank.asc(), Product.created_at.asc())
        return (Product.created_at.desc(), Product.id.desc())

    async def _run_semantic_search(
        self,
        session: AsyncSession,
        *,
        base_conditions: list[object],
        needs_category_join: bool,
        query_vector: list[float],
        sort_by: str | None,
        page: int,
        page_size: int,
    ) -> tuple[list[Product], int]:
        conditions = [*base_conditions, Product.embedding.is_not(None)]  # type: ignore[union-attr]
        count_stmt = select(func.count(Product.id))
        items_stmt = select(Product)

        if needs_category_join:
            count_stmt = count_stmt.join(Category, Product.category_id == Category.id)
            items_stmt = items_stmt.join(Category, Product.category_id == Category.id)

        distance_expr = Product.embedding.cosine_distance(query_vector)  # type: ignore[union-attr]
        conditions.append(distance_expr <= 0.45)
        total = int((await session.exec(count_stmt.where(*conditions))).one())  # type: ignore[arg-type]
        if sort_by and sort_by.strip().lower() in {
            "price",
            "price_asc",
            "price_desc",
            "newest",
            "ending_soon",
        }:
            order_clauses = (*self._sort_clauses(sort_by), distance_expr.asc())
        else:
            order_clauses = (distance_expr.asc(), Product.created_at.desc())

        offset = (page - 1) * page_size
        items_stmt = (
            items_stmt.where(*conditions)  # type: ignore[arg-type]
            .options(selectinload(Product.images))
            .execution_options(populate_existing=True)
            .order_by(*order_clauses)
            .offset(offset)
            .limit(page_size)
        )
        items = list((await session.exec(items_stmt)).all())
        return items, total

    async def _run_keyword_fallback(
        self,
        session: AsyncSession,
        *,
        base_conditions: list[object],
        needs_category_join: bool,
        keyword_text: str,
        sort_by: str | None,
        page: int,
        page_size: int,
    ) -> tuple[list[Product], int]:
        conditions = list(base_conditions)
        tokens = [tok for tok in re.split(r"\s+", keyword_text.strip()) if len(tok) >= 2]
        if tokens:
            token_clauses = []
            for tok in tokens:
                pattern = f"%{_escape_ilike(tok)}%"
                token_clauses.append(
                    or_(
                        Product.title.ilike(pattern, escape="\\"),
                        Product.description.ilike(pattern, escape="\\"),
                    )
                )
            conditions.append(and_(*token_clauses))

        count_stmt = select(func.count(Product.id))
        items_stmt = select(Product)

        if needs_category_join:
            count_stmt = count_stmt.join(Category, Product.category_id == Category.id)
            items_stmt = items_stmt.join(Category, Product.category_id == Category.id)

        total = int((await session.exec(count_stmt.where(*conditions))).one())  # type: ignore[arg-type]

        offset = (page - 1) * page_size
        items_stmt = (
            items_stmt.where(*conditions)  # type: ignore[arg-type]
            .options(selectinload(Product.images))
            .execution_options(populate_existing=True)
            .order_by(*self._sort_clauses(sort_by))
            .offset(offset)
            .limit(page_size)
        )
        items = list((await session.exec(items_stmt)).all())
        return items, total

