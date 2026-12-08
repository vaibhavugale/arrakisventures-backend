import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, Query, WebSocket, WebSocketDisconnect, status
from fastapi.responses import StreamingResponse
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.database import get_session
from app.core.dependencies import (
    get_optional_current_user,
    require_buyer,
    require_product_manager,
)
from app.enums.marketplace import ListingType, ProductStatus
from app.models.user import User
from app.schemas.ai import RecommendationResponse
from app.schemas.order import (
    BidHistoryResponse,
    BidResponse,
    CheckoutRequest,
    OrderResponse,
    PlaceBidRequest,
)
from app.schemas.product import (
    ProductCreate,
    ProductDeleteResponse,
    ProductListResponse,
    ProductResponse,
    ProductSortBy,
    ProductUpdate,
)
from app.services.ai_provider import AIProvider, get_ai_provider
from app.services.auction_service import AuctionService
from app.services.product_service import ProductService
from app.services.recommendation_service import RecommendationService
from app.services.sse_service import auction_sse_broker, auction_ws_manager

router = APIRouter()


def get_product_service() -> ProductService:
    """Provide the ProductService instance."""
    return ProductService()


def get_recommendation_service() -> RecommendationService:
    """Provide the RecommendationService instance."""
    return RecommendationService()


def get_auction_service() -> AuctionService:
    """Provide the AuctionService instance."""
    return AuctionService()


@router.post(
    "",
    response_model=ProductResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new product",
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Insufficient permissions"},
        404: {"description": "Category not found"},
        422: {"description": "Validation error"},
    },
)
async def create_product(
    payload: ProductCreate,
    background_tasks: BackgroundTasks,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_product_manager),
    service: ProductService = Depends(get_product_service),
    ai_provider: AIProvider = Depends(get_ai_provider),
) -> ProductResponse:
    """Create a DRAFT product owned by the authenticated seller/admin."""
    return await service.create_product(
        session,
        current_user,
        payload,
        background_tasks=background_tasks,
        ai_provider=ai_provider,
    )


@router.get(
    "",
    response_model=ProductListResponse,
    summary="List products with pagination, search, filters, and sorting",
)
async def list_products(
    page: int = Query(default=1, ge=1, description="1-based page number"),
    page_size: int = Query(
        default=20,
        ge=1,
        le=100,
        description="Number of products per page",
    ),
    search: str | None = Query(
        default=None,
        min_length=1,
        max_length=200,
        description="Keyword search across product title and description",
    ),
    category_id: uuid.UUID | None = Query(
        default=None,
        description="Filter by category UUID",
    ),
    category_slug: str | None = Query(
        default=None,
        min_length=1,
        max_length=120,
        description="Filter by category slug",
    ),
    listing_type: ListingType | None = Query(
        default=None,
        description="Filter by listing type",
    ),
    product_status: ProductStatus | None = Query(
        default=None,
        alias="status",
        description="Filter by product status (drafts/inactive visible only to owner)",
    ),
    sort_by: ProductSortBy = Query(
        default=ProductSortBy.NEWEST,
        description="Sort order: newest, price, price_asc, price_desc, or ending_soon",
    ),
    session: AsyncSession = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user),
    service: ProductService = Depends(get_product_service),
) -> ProductListResponse:
    """Return non-deleted products visible to the caller."""
    return await service.list_products(
        session,
        current_user,
        page=page,
        page_size=page_size,
        search=search,
        category_id=category_id,
        category_slug=category_slug,
        listing_type=listing_type,
        product_status=product_status,
        sort_by=sort_by,
    )


@router.get(
    "/my-wins",
    response_model=list[ProductResponse],
    summary="List won auction products for the current buyer (My Wins)",
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Only BUYER accounts have wins"},
    },
)
async def get_my_wins(
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_buyer),
    service: AuctionService = Depends(get_auction_service),
) -> list[ProductResponse]:
    """Return all auction/buy-now products won by the logged-in buyer."""
    return await service.get_my_wins(session, current_user)


@router.get(
    "/{product_id}/recommendations",
    response_model=RecommendationResponse,
    summary="Get similar product recommendations",
    responses={
        403: {"description": "Draft/inactive product belongs to another seller"},
        404: {"description": "Product not found or deleted"},
    },
)
async def get_product_recommendations(
    product_id: uuid.UUID,
    limit: int = Query(default=6, ge=1, le=20, description="Max recommendations"),
    session: AsyncSession = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user),
    service: RecommendationService = Depends(get_recommendation_service),
) -> RecommendationResponse:
    """Return similar ACTIVE products ranked by pgvector cosine distance or category fallback."""
    return await service.get_recommendations(
        session,
        current_user,
        product_id,
        limit=limit,
    )


@router.get(
    "/{product_id}",
    response_model=ProductResponse,
    summary="Get product details by ID",
    responses={
        403: {"description": "Draft/inactive product belongs to another seller"},
        404: {"description": "Product not found or deleted"},
    },
)
async def get_product(
    product_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user),
    service: ProductService = Depends(get_product_service),
) -> ProductResponse:
    """Retrieve a single non-deleted product and its images."""
    return await service.get_product_by_id(session, current_user, product_id)


@router.put(
    "/{product_id}",
    response_model=ProductResponse,
    summary="Update an existing product",
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Insufficient permissions"},
        404: {"description": "Product or category not found"},
        422: {"description": "Validation error"},
    },
)
@router.patch(
    "/{product_id}",
    response_model=ProductResponse,
    summary="Partially update an existing product",
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Insufficient permissions"},
        404: {"description": "Product or category not found"},
        422: {"description": "Validation error"},
    },
)
async def update_product(
    product_id: uuid.UUID,
    payload: ProductUpdate,
    background_tasks: BackgroundTasks,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_product_manager),
    service: ProductService = Depends(get_product_service),
    ai_provider: AIProvider = Depends(get_ai_provider),
) -> ProductResponse:
    """Update product fields, pricing, category, status, and images."""
    return await service.update_product(
        session,
        current_user,
        product_id,
        payload,
        background_tasks=background_tasks,
        ai_provider=ai_provider,
    )


@router.delete(
    "/{product_id}",
    response_model=ProductDeleteResponse,
    summary="Soft-delete a product",
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Insufficient permissions"},
        404: {"description": "Product not found"},
    },
)
async def delete_product(
    product_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_product_manager),
    service: ProductService = Depends(get_product_service),
) -> ProductDeleteResponse:
    """Soft-delete a product by setting is_deleted to true."""
    return await service.delete_product(session, current_user, product_id)


@router.post(
    "/{product_id}/bids",
    response_model=BidResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Place a bid on an auction product",
    responses={
        400: {"description": "Bid below minimum increment or not an auction"},
        401: {"description": "Authentication required"},
        403: {"description": "Only BUYER accounts can place bids"},
        404: {"description": "Product not found"},
        409: {"description": "Auction closed, ended, or not started"},
    },
)
async def place_bid(
    product_id: uuid.UUID,
    payload: PlaceBidRequest,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_buyer),
    service: AuctionService = Depends(get_auction_service),
) -> BidResponse:
    """Place a concurrency-safe bid using SELECT ... FOR UPDATE on the product row."""
    return await service.place_bid(session, current_user, product_id, payload)


@router.get(
    "/{product_id}/bids",
    response_model=BidHistoryResponse,
    summary="Get bid history for an auction product (masked bidder names)",
    responses={404: {"description": "Product not found"}},
)
async def get_bid_history(
    product_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    service: AuctionService = Depends(get_auction_service),
) -> BidHistoryResponse:
    """Return bid history newest/highest first with masked bidder names."""
    return await service.get_bid_history(session, product_id)


@router.post(
    "/{product_id}/close",
    response_model=ProductResponse,
    summary="Close an ended auction product on the server",
    responses={
        400: {"description": "Fixed-price product cannot be closed"},
        404: {"description": "Product not found"},
        409: {"description": "Auction already closed or not yet ended"},
    },
)
async def close_auction(
    product_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    service: AuctionService = Depends(get_auction_service),
) -> ProductResponse:
    """Close an ended auction and assign winner (SOLD) or NO_SALE."""
    return await service.close_auction(session, product_id)


@router.post(
    "/{product_id}/pay",
    response_model=OrderResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Pay for a won auction product (My Wins -> Pay Now)",
    responses={
        401: {"description": "Authentication required"},
        402: {"description": "Mocked payment failed"},
        403: {"description": "Not the auction winner or not a BUYER"},
        404: {"description": "Product not found"},
        409: {"description": "Item not SOLD or already paid"},
    },
)
async def pay_won_product(
    product_id: uuid.UUID,
    payload: CheckoutRequest,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_buyer),
    service: AuctionService = Depends(get_auction_service),
) -> OrderResponse:
    """Complete mocked payment for a won auction product and create an Order."""
    return await service.pay_for_won_product(session, current_user, product_id, payload)


@router.get(
    "/{product_id}/events",
    summary="Subscribe to real-time SSE events for an auction product",
)
async def stream_product_auction_events(product_id: uuid.UUID) -> StreamingResponse:
    """Stream Server-Sent Events for live bid and Buy Now updates."""
    return StreamingResponse(
        auction_sse_broker.subscribe(product_id),
        media_type="text/event-stream",
    )


@router.websocket("/{product_id}/ws")
async def product_auction_websocket(
    websocket: WebSocket,
    product_id: uuid.UUID,
) -> None:
    """WebSocket endpoint that notifies frontend clients when bids or auction state change."""
    await auction_ws_manager.connect(product_id, websocket)
    try:
        while True:
            # Keep connection open and ignore/handle optional client ping messages
            await websocket.receive_text()
    except WebSocketDisconnect:
        auction_ws_manager.disconnect(product_id, websocket)

