from fastapi import APIRouter

from app.api.v1.endpoints import (
    ai,
    auth,
    cart,
    categories,
    orders,
    product_images,
    products,
    users,
)

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth.router, prefix="/auth", tags=["Auth"])
api_router.include_router(users.router, prefix="/users", tags=["Users"])
api_router.include_router(categories.router, prefix="/categories", tags=["Categories"])
api_router.include_router(products.router, prefix="/products", tags=["Products"])
api_router.include_router(ai.router, prefix="/ai", tags=["AI Search"])
api_router.include_router(cart.router, prefix="/cart", tags=["Cart"])
api_router.include_router(orders.checkout_router, prefix="/checkout", tags=["Checkout"])
api_router.include_router(orders.orders_router, prefix="/orders", tags=["Orders"])
api_router.include_router(
    product_images.standalone_router,
    prefix="/product-images",
    tags=["Product Images"],
)
api_router.include_router(
    product_images.router,
    prefix="/products/{product_id}/images",
    tags=["Product Images"],
)
