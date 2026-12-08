import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.endpoints import ai as ai_endpoints
from app.api.v1.endpoints import cart as cart_endpoints
from app.api.v1.endpoints import orders as order_endpoints
from app.api.v1.endpoints import products as product_endpoints
from app.api.v1.router import api_router
from app.core.config import settings
from app.core.database import dispose_engine, verify_database_connection
from app.workers.embedding_worker import run_embedding_worker


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Verify database connectivity on startup, run embedding worker, and clean up."""
    await verify_database_connection()
    stop_event = asyncio.Event()
    worker_task = asyncio.create_task(run_embedding_worker(stop_event))
    try:
        yield
    finally:
        stop_event.set()
        worker_task.cancel()
        try:
            await worker_task
        except asyncio.CancelledError:
            pass
        await dispose_engine()


app = FastAPI(
    title=settings.APP_NAME,
    debug=settings.DEBUG,
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials="*" not in settings.CORS_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(api_router)
app.include_router(ai_endpoints.router, prefix="/ai", tags=["AI Search"])
app.include_router(product_endpoints.router, prefix="/products", tags=["Products"])
app.include_router(cart_endpoints.router, prefix="/cart", tags=["Cart"])
app.include_router(order_endpoints.checkout_router, prefix="/checkout", tags=["Checkout"])
app.include_router(order_endpoints.orders_router, prefix="/orders", tags=["Orders"])


@app.get("/health", tags=["Health"], summary="Health check")
async def health_check() -> dict[str, str]:
    """Return service health status."""
    return {"status": "ok"}

