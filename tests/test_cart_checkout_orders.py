import asyncio
from collections.abc import AsyncIterator
from datetime import timedelta
from decimal import Decimal
import uuid

from httpx import ASGITransport, AsyncClient
import pytest
import pytest_asyncio
from sqlmodel import select

from app.core.database import async_session_factory, dispose_engine
from app.core.security import create_access_token, hash_password
from app.enums.marketplace import (
    AuctionStatus,
    ListingType,
    OrderType,
    ProductStatus,
    UserRole,
)
from app.main import app
from app.models.base import utc_now
from app.models.bid import Bid
from app.models.cart_item import CartItem
from app.models.category import Category
from app.models.order import Order
from app.models.product import Product
from app.models.user import User
from app.services.sse_service import auction_sse_broker


@pytest_asyncio.fixture
async def commerce_context() -> AsyncIterator[dict[str, object]]:
    """Provision seller, two buyers, category, and clean DB teardown."""
    suffix = uuid.uuid4().hex[:8]
    seller = User(
        name="Commerce Seller",
        email=f"comm-seller-{suffix}@example.com",
        password_hash=hash_password("Pass!1234"),
        role=UserRole.SELLER,
    )
    buyer1 = User(
        name="Buyer One",
        email=f"comm-buyer1-{suffix}@example.com",
        password_hash=hash_password("Pass!1234"),
        role=UserRole.BUYER,
    )
    buyer2 = User(
        name="Buyer Two",
        email=f"comm-buyer2-{suffix}@example.com",
        password_hash=hash_password("Pass!1234"),
        role=UserRole.BUYER,
    )
    category = Category(
        name=f"Commerce Cat {suffix}",
        slug=f"commerce-cat-{suffix}",
    )

    async with async_session_factory() as session:
        session.add_all([seller, buyer1, buyer2, category])
        await session.commit()

    seller_headers = {
        "Authorization": f"Bearer {create_access_token(seller.id, seller.role.value)}"
    }
    buyer1_headers = {
        "Authorization": f"Bearer {create_access_token(buyer1.id, buyer1.role.value)}"
    }
    buyer2_headers = {
        "Authorization": f"Bearer {create_access_token(buyer2.id, buyer2.role.value)}"
    }

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            yield {
                "client": client,
                "seller": seller,
                "buyer1": buyer1,
                "buyer2": buyer2,
                "category": category,
                "seller_headers": seller_headers,
                "buyer1_headers": buyer1_headers,
                "buyer2_headers": buyer2_headers,
            }
    finally:
        async with async_session_factory() as cleanup:
            user_ids = [seller.id, buyer1.id, buyer2.id]
            orders = (
                await cleanup.exec(select(Order).where(Order.user_id.in_(user_ids)))  # type: ignore[attr-defined]
            ).all()
            for ord_row in orders:
                await cleanup.delete(ord_row)
            await cleanup.flush()

            cart_rows = (
                await cleanup.exec(select(CartItem).where(CartItem.user_id.in_(user_ids)))  # type: ignore[attr-defined]
            ).all()
            for ci in cart_rows:
                await cleanup.delete(ci)
            await cleanup.flush()

            bids = (
                await cleanup.exec(select(Bid).where(Bid.bidder_id.in_(user_ids)))  # type: ignore[attr-defined]
            ).all()
            for b in bids:
                await cleanup.delete(b)
            await cleanup.flush()

            prods = (
                await cleanup.exec(select(Product).where(Product.seller_id == seller.id))
            ).all()
            for p in prods:
                await cleanup.delete(p)
            await cleanup.flush()

            cat = await cleanup.get(Category, category.id)
            if cat is not None:
                await cleanup.delete(cat)
            for uid in user_ids:
                u = await cleanup.get(User, uid)
                if u is not None:
                    await cleanup.delete(u)
            await cleanup.commit()
        await dispose_engine()


@pytest.mark.asyncio
async def test_cart_crud_role_and_listing_validations(
    commerce_context: dict[str, object],
) -> None:
    """Verify BUYER-only access, quantity validation, increment, update, delete, and listing rules."""
    client: AsyncClient = commerce_context["client"]  # type: ignore[assignment]
    seller: User = commerce_context["seller"]  # type: ignore[assignment]
    category: Category = commerce_context["category"]  # type: ignore[assignment]
    seller_headers: dict[str, str] = commerce_context["seller_headers"]  # type: ignore[assignment]
    buyer1_headers: dict[str, str] = commerce_context["buyer1_headers"]  # type: ignore[assignment]
    buyer2_headers: dict[str, str] = commerce_context["buyer2_headers"]  # type: ignore[assignment]

    now = utc_now()
    fixed_prod = Product(
        seller_id=seller.id,
        category_id=category.id,
        title="Mechanical Mouse",
        description="Wireless gaming mouse",
        listing_type=ListingType.FIXED_PRICE,
        price=Decimal("2500.00"),
        stock=5,
        status=ProductStatus.ACTIVE,
    )
    auction_only = Product(
        seller_id=seller.id,
        category_id=category.id,
        title="Auction Only Painting",
        description="Oil painting",
        listing_type=ListingType.AUCTION,
        starting_price=Decimal("5000.00"),
        min_bid_increment=Decimal("500.00"),
        auction_start_time=now - timedelta(minutes=5),
        auction_end_time=now + timedelta(minutes=30),
        auction_status=AuctionStatus.ACTIVE,
        stock=1,
        status=ProductStatus.ACTIVE,
    )
    buy_now_prod = Product(
        seller_id=seller.id,
        category_id=category.id,
        title="Buy Now Headphones",
        description="Studio headphones",
        listing_type=ListingType.AUCTION_WITH_BUY_NOW,
        starting_price=Decimal("3000.00"),
        buy_now_price=Decimal("8000.00"),
        min_bid_increment=Decimal("250.00"),
        auction_start_time=now - timedelta(minutes=5),
        auction_end_time=now + timedelta(minutes=30),
        auction_status=AuctionStatus.ACTIVE,
        stock=1,
        status=ProductStatus.ACTIVE,
    )
    async with async_session_factory() as session:
        session.add_all([fixed_prod, auction_only, buy_now_prod])
        await session.commit()

    # Non-buyer rejected with 403
    assert (await client.get("/cart", headers=seller_headers)).status_code == 403

    # Reject quantity <= 0 or float
    assert (
        await client.post(
            "/cart/items",
            json={"product_id": str(fixed_prod.id), "quantity": 0},
            headers=buyer1_headers,
        )
    ).status_code == 422
    assert (
        await client.post(
            "/cart/items",
            json={"product_id": str(fixed_prod.id), "quantity": 1.5},
            headers=buyer1_headers,
        )
    ).status_code == 422

    # Reject AUCTION-only item -> 400
    auc_res = await client.post(
        "/cart/items",
        json={"product_id": str(auction_only.id), "quantity": 1},
        headers=buyer1_headers,
    )
    assert auc_res.status_code == 400

    # Reject AUCTION_WITH_BUY_NOW with quantity > 1 -> 400
    bn_bad = await client.post(
        "/cart/items",
        json={"product_id": str(buy_now_prod.id), "quantity": 2},
        headers=buyer1_headers,
    )
    assert bn_bad.status_code == 400

    # Add FIXED_PRICE twice -> increments quantity in a single row
    add1 = await client.post(
        "/cart/items",
        json={"product_id": str(fixed_prod.id), "quantity": 2},
        headers=buyer1_headers,
    )
    assert add1.status_code == 201
    add2 = await client.post(
        "/cart/items",
        json={"product_id": str(fixed_prod.id), "quantity": 1},
        headers=buyer1_headers,
    )
    assert add2.status_code == 201
    cart = add2.json()
    assert len(cart["items"]) == 1
    assert cart["items"][0]["quantity"] == 3
    assert Decimal(cart["subtotal"]) == Decimal("7500.00")
    item_id = cart["items"][0]["id"]

    # Other buyer cannot delete buyer1's item -> 403
    assert (
        await client.delete(f"/cart/items/{item_id}", headers=buyer2_headers)
    ).status_code == 403

    # PATCH quantity <= 0 removes item
    rm_patch = await client.patch(
        f"/cart/items/{item_id}",
        json={"quantity": 0},
        headers=buyer1_headers,
    )
    assert rm_patch.status_code == 200
    assert rm_patch.json()["items"] == []


@pytest.mark.asyncio
async def test_bidding_concurrency_anti_sniping_and_masked_history(
    commerce_context: dict[str, object],
) -> None:
    """Verify increment check, concurrent identical bids, anti-sniping, and masked bid history."""
    client: AsyncClient = commerce_context["client"]  # type: ignore[assignment]
    seller: User = commerce_context["seller"]  # type: ignore[assignment]
    category: Category = commerce_context["category"]  # type: ignore[assignment]
    buyer1_headers: dict[str, str] = commerce_context["buyer1_headers"]  # type: ignore[assignment]
    buyer2_headers: dict[str, str] = commerce_context["buyer2_headers"]  # type: ignore[assignment]

    now = utc_now()
    # End time is 90 seconds from now -> triggers 2-minute anti-sniping extension
    initial_end = now + timedelta(seconds=90)
    prod = Product(
        seller_id=seller.id,
        category_id=category.id,
        title="Anti-Sniping Camera",
        description="Auction item ending in 90s",
        listing_type=ListingType.AUCTION,
        starting_price=Decimal("1000.00"),
        min_bid_increment=Decimal("100.00"),
        auction_start_time=now - timedelta(minutes=10),
        auction_end_time=initial_end,
        auction_status=AuctionStatus.ACTIVE,
        stock=1,
        status=ProductStatus.ACTIVE,
    )
    async with async_session_factory() as session:
        session.add(prod)
        await session.commit()

    # Bid below starting_price rejected -> 400
    low_bid = await client.post(
        f"/products/{prod.id}/bids",
        json={"amount": "900.00"},
        headers=buyer1_headers,
    )
    assert low_bid.status_code == 400

    # Two concurrent identical bids of 1000.00 -> exactly one succeeds (201), one fails (400)
    b1, b2 = await asyncio.gather(
        client.post(f"/products/{prod.id}/bids", json={"amount": "1000.00"}, headers=buyer1_headers),
        client.post(f"/products/{prod.id}/bids", json={"amount": "1000.00"}, headers=buyer2_headers),
    )
    assert sorted([b1.status_code, b2.status_code]) == [201, 400]

    # Anti-sniping extended auction_end_time by 2 minutes
    async with async_session_factory() as session:
        refreshed = await session.get(Product, prod.id)
        assert refreshed is not None
        assert refreshed.auction_end_time is not None
        assert refreshed.auction_end_time >= initial_end + timedelta(minutes=2)

    # Bid history masks bidder names
    hist = await client.get(f"/products/{prod.id}/bids")
    assert hist.status_code == 200
    hist_body = hist.json()
    assert Decimal(hist_body["highest_bid"]) == Decimal("1000.00")
    assert len(hist_body["items"]) == 1
    assert "*" in hist_body["items"][0]["bidder_name"]


@pytest.mark.asyncio
async def test_checkout_simulate_failure_and_stale_cart_stock(
    commerce_context: dict[str, object],
) -> None:
    """Verify 402 on simulate_failure and 409 when another buyer depletes stock first."""
    client: AsyncClient = commerce_context["client"]  # type: ignore[assignment]
    seller: User = commerce_context["seller"]  # type: ignore[assignment]
    category: Category = commerce_context["category"]  # type: ignore[assignment]
    buyer1_headers: dict[str, str] = commerce_context["buyer1_headers"]  # type: ignore[assignment]
    buyer2_headers: dict[str, str] = commerce_context["buyer2_headers"]  # type: ignore[assignment]

    prod = Product(
        seller_id=seller.id,
        category_id=category.id,
        title="Limited Edition Keyboard",
        description="Only 2 units left",
        listing_type=ListingType.FIXED_PRICE,
        price=Decimal("4000.00"),
        stock=2,
        status=ProductStatus.ACTIVE,
    )
    async with async_session_factory() as session:
        session.add(prod)
        await session.commit()

    assert (
        await client.post(
            "/checkout",
            json={"payment_method": "MOCK_CARD"},
            headers=buyer1_headers,
        )
    ).status_code == 400

    await client.post(
        "/cart/items",
        json={"product_id": str(prod.id), "quantity": 2},
        headers=buyer1_headers,
    )
    await client.post(
        "/cart/items",
        json={"product_id": str(prod.id), "quantity": 1},
        headers=buyer2_headers,
    )

    fail_res = await client.post(
        "/checkout",
        json={"payment_method": "MOCK_UPI", "simulate_failure": True},
        headers=buyer1_headers,
    )
    assert fail_res.status_code == 402
    assert len((await client.get("/cart", headers=buyer1_headers)).json()["items"]) == 1

    b2_res = await client.post(
        "/checkout",
        json={"payment_method": "MOCK_CARD"},
        headers=buyer2_headers,
    )
    assert b2_res.status_code == 201

    b1_res = await client.post(
        "/checkout",
        json={"payment_method": "MOCK_CARD"},
        headers=buyer1_headers,
    )
    assert b1_res.status_code == 409
    assert "Limited Edition Keyboard" in b1_res.json()["detail"]


@pytest.mark.asyncio
async def test_concurrent_checkout_prevents_overselling(
    commerce_context: dict[str, object],
) -> None:
    """Two concurrent checkouts for the last 1 unit -> exactly one succeeds (201) and one gets 409."""
    client: AsyncClient = commerce_context["client"]  # type: ignore[assignment]
    seller: User = commerce_context["seller"]  # type: ignore[assignment]
    category: Category = commerce_context["category"]  # type: ignore[assignment]
    buyer1_headers: dict[str, str] = commerce_context["buyer1_headers"]  # type: ignore[assignment]
    buyer2_headers: dict[str, str] = commerce_context["buyer2_headers"]  # type: ignore[assignment]

    last_item = Product(
        seller_id=seller.id,
        category_id=category.id,
        title="Last Unit Camera",
        description="Single unit available",
        listing_type=ListingType.FIXED_PRICE,
        price=Decimal("25000.00"),
        stock=1,
        status=ProductStatus.ACTIVE,
    )
    async with async_session_factory() as session:
        session.add(last_item)
        await session.commit()

    await client.post(
        "/cart/items",
        json={"product_id": str(last_item.id), "quantity": 1},
        headers=buyer1_headers,
    )
    await client.post(
        "/cart/items",
        json={"product_id": str(last_item.id), "quantity": 1},
        headers=buyer2_headers,
    )

    res1, res2 = await asyncio.gather(
        client.post("/checkout", json={"payment_method": "MOCK_CARD"}, headers=buyer1_headers),
        client.post("/checkout", json={"payment_method": "MOCK_CARD"}, headers=buyer2_headers),
    )
    assert sorted([res1.status_code, res2.status_code]) == [201, 409]

    async with async_session_factory() as session:
        refreshed = await session.get(Product, last_item.id)
        assert refreshed is not None
        assert refreshed.stock == 0


@pytest.mark.asyncio
async def test_concurrent_buy_now_vs_bid_race_condition(
    commerce_context: dict[str, object],
) -> None:
    """Concurrent Buy Now checkout and Bid on Product serialize via FOR UPDATE."""
    client: AsyncClient = commerce_context["client"]  # type: ignore[assignment]
    seller: User = commerce_context["seller"]  # type: ignore[assignment]
    category: Category = commerce_context["category"]  # type: ignore[assignment]
    buyer1_headers: dict[str, str] = commerce_context["buyer1_headers"]  # type: ignore[assignment]
    buyer2_headers: dict[str, str] = commerce_context["buyer2_headers"]  # type: ignore[assignment]

    now = utc_now()
    prod = Product(
        seller_id=seller.id,
        category_id=category.id,
        title="Race Condition Watch",
        description="Buy Now vs Bid test",
        listing_type=ListingType.AUCTION_WITH_BUY_NOW,
        starting_price=Decimal("10000.00"),
        buy_now_price=Decimal("20000.00"),
        min_bid_increment=Decimal("500.00"),
        auction_start_time=now - timedelta(minutes=5),
        auction_end_time=now + timedelta(minutes=20),
        auction_status=AuctionStatus.ACTIVE,
        stock=1,
        status=ProductStatus.ACTIVE,
    )
    async with async_session_factory() as session:
        session.add(prod)
        await session.commit()

    sse_queue: asyncio.Queue[str] = asyncio.Queue()

    async def _collect_sse() -> None:
        async for msg in auction_sse_broker.subscribe(prod.id):
            await sse_queue.put(msg)
            if "AUCTION_CLOSED" in msg:
                break

    sse_task = asyncio.create_task(_collect_sse())
    await asyncio.sleep(0.05)

    await client.post(
        "/cart/items",
        json={"product_id": str(prod.id), "quantity": 1},
        headers=buyer1_headers,
    )

    buy_now_res, bid_res = await asyncio.gather(
        client.post("/checkout", json={"payment_method": "MOCK_UPI"}, headers=buyer1_headers),
        client.post(
            f"/products/{prod.id}/bids",
            json={"amount": "11000.00"},
            headers=buyer2_headers,
        ),
    )

    assert buy_now_res.status_code == 201
    assert buy_now_res.json()["order_type"] == OrderType.BUY_NOW.value
    assert bid_res.status_code in (201, 409)

    late_bid = await client.post(
        f"/products/{prod.id}/bids",
        json={"amount": "12000.00"},
        headers=buyer2_headers,
    )
    assert late_bid.status_code == 409

    sse_events: list[str] = []
    while not sse_queue.empty():
        sse_events.append(await sse_queue.get())
    if not any("AUCTION_CLOSED" in e for e in sse_events):
        msg = await asyncio.wait_for(sse_queue.get(), timeout=2.0)
        sse_events.append(msg)
    sse_task.cancel()
    assert any("AUCTION_CLOSED" in e for e in sse_events)


@pytest.mark.asyncio
async def test_auction_close_my_wins_pay_now_double_pay_and_order_history(
    commerce_context: dict[str, object],
) -> None:
    """Verify server-side close, /products/my-wins, /products/{id}/pay, double-pay 409, and /orders."""
    client: AsyncClient = commerce_context["client"]  # type: ignore[assignment]
    seller: User = commerce_context["seller"]  # type: ignore[assignment]
    buyer1: User = commerce_context["buyer1"]  # type: ignore[assignment]
    category: Category = commerce_context["category"]  # type: ignore[assignment]
    buyer1_headers: dict[str, str] = commerce_context["buyer1_headers"]  # type: ignore[assignment]
    buyer2_headers: dict[str, str] = commerce_context["buyer2_headers"]  # type: ignore[assignment]

    now = utc_now()
    won_prod = Product(
        seller_id=seller.id,
        category_id=category.id,
        title="Won Vintage Guitar",
        description="1968 acoustic guitar",
        listing_type=ListingType.AUCTION,
        starting_price=Decimal("15000.00"),
        min_bid_increment=Decimal("500.00"),
        auction_start_time=now - timedelta(hours=2),
        auction_end_time=now - timedelta(minutes=1),
        auction_status=AuctionStatus.ACTIVE,
        highest_bid=Decimal("22500.00"),
        highest_bidder_id=buyer1.id,
        stock=1,
        status=ProductStatus.ACTIVE,
    )
    async with async_session_factory() as session:
        session.add(won_prod)
        await session.commit()

    # Server closes ended auction -> SOLD to buyer1, stock=0
    close_res = await client.post(f"/products/{won_prod.id}/close")
    assert close_res.status_code == 200, close_res.text
    assert close_res.json()["auction_status"] == AuctionStatus.SOLD.value
    assert close_res.json()["winner_id"] == str(buyer1.id)
    assert close_res.json()["stock"] == 0

    # My Wins shows unpaid won product
    wins_res = await client.get("/products/my-wins", headers=buyer1_headers)
    assert wins_res.status_code == 200
    assert any(w["id"] == str(won_prod.id) and w["is_paid"] is False for w in wins_res.json())

    # Non-winner cannot pay -> 403
    assert (
        await client.post(
            f"/products/{won_prod.id}/pay",
            json={"payment_method": "MOCK_CARD"},
            headers=buyer2_headers,
        )
    ).status_code == 403

    # Winner pays -> 201
    pay_res = await client.post(
        f"/products/{won_prod.id}/pay",
        json={"payment_method": "MOCK_CARD"},
        headers=buyer1_headers,
    )
    assert pay_res.status_code == 201, pay_res.text
    order = pay_res.json()
    assert order["order_type"] == OrderType.AUCTION_WIN.value
    assert Decimal(order["total_amount"]) == Decimal("22500.00")
    assert order["payment_reference"].startswith("MOCK-")

    # Double pay -> 409 Conflict
    assert (
        await client.post(
            f"/products/{won_prod.id}/pay",
            json={"payment_method": "MOCK_CARD"},
            headers=buyer1_headers,
        )
    ).status_code == 409

    # Order history ownership checks
    hist_res = await client.get("/orders", headers=buyer1_headers)
    assert hist_res.status_code == 200
    assert hist_res.json()["total"] == 1
    assert hist_res.json()["items"][0]["id"] == order["id"]

    assert (
        await client.get(f"/orders/{order['id']}", headers=buyer1_headers)
    ).status_code == 200
    assert (
        await client.get(f"/orders/{order['id']}", headers=buyer2_headers)
    ).status_code == 403
