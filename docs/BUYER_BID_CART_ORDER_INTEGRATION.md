# Buyer Integration Guide: Bidding, Live SSE, Cart, Checkout, My Wins & Order History

All endpoints below are prefixed with `/api/v1` and expect `Authorization: Bearer <access_token>` (with `role: "BUYER"`) unless marked public.

---

## 1. Product Auction Fields & Rules

Auctions live directly on the `Product` resource (no separate `/auctions` resource).

When `listing_type` is `AUCTION` or `AUCTION_WITH_BUY_NOW`:
- `stock` is strictly `1` while active (and `0` once `SOLD`, `BOUGHT_NOW`, or `NO_SALE`).
- `auction_start_time` & `auction_end_time` (ISO-8601 UTC timestamps) define the active bidding window.
- `auction_status`: `ACTIVE | SOLD | BOUGHT_NOW | NO_SALE | CANCELLED` (`null` for `FIXED_PRICE`).
- `starting_price`, `min_bid_increment`, `buy_now_price` (only for `AUCTION_WITH_BUY_NOW`).
- `highest_bid`, `highest_bidder_id`, `winner_id`, `is_paid`.

---

## 2. Live Bidding & Bid History

### 2.1 Place a Bid — `POST /api/v1/products/{product_id}/bids`
- **Role:** `BUYER` (`403` for `SELLER` / `ADMIN`).
- **Concurrency:** Uses row-level `SELECT ... FOR UPDATE` on `products`.
- **Anti-Sniping:** If a valid bid arrives within the last 2 minutes before `auction_end_time`, the server extends `auction_end_time` by +2 minutes and emits an `auction_extended` SSE event.
- **Minimum Valid Bid:**
  - First bid: `amount >= starting_price`
  - Subsequent bids: `amount >= highest_bid + min_bid_increment`

**Request:**
```json
{
  "amount": "550.00"
}
```

**Response (`201 Created`):**
```json
{
  "id": "uuid",
  "product_id": "uuid",
  "bidder_id": "uuid",
  "amount": "550.00",
  "created_at": "2026-12-08T10:00:00Z"
}
```

**Error Codes:**
- `400`: Not an auction product, or bid amount below minimum required bid.
- `403`: Non-buyer role.
- `404`: Product not found or not `ACTIVE`.
- `409`: Auction not yet started, already closed, or ended (`end_time` passed).

---

### 2.2 Get Bid History — `GET /api/v1/products/{product_id}/bids`
- **Public** (no auth required).
- Returns bids sorted highest/newest first with masked bidder names (e.g., `"R***l"`).

**Response (`200 OK`):**
```json
{
  "product_id": "uuid",
  "auction_status": "ACTIVE",
  "highest_bid": "550.00",
  "auction_end_time": "2026-12-08T12:00:00Z",
  "items": [
    {
      "id": "uuid",
      "product_id": "uuid",
      "bidder_name": "R***l",
      "amount": "550.00",
      "created_at": "2026-12-08T10:00:00Z"
    }
  ]
}
```

---

### 2.3 Close Ended Auction — `POST /api/v1/products/{product_id}/close`
- Server-side close when `now >= auction_end_time`.
- Sets `stock = 0` and transitions `auction_status` to `SOLD` (with `winner_id = highest_bidder_id`) or `NO_SALE`.
- Emits `auction_closed` SSE event.
- Returns updated `ProductResponse`.

---

### 2.4 Live Auction Updates (SSE) — `GET /api/v1/products/{product_id}/events`
Subscribe using `EventSource` on the product detail page:

```ts
const es = new EventSource(`${API_BASE}/api/v1/products/${productId}/events`);

es.addEventListener("bid_placed", (e) => {
  const data = JSON.parse(e.data);
  // { product_id, highest_bid, bidder_name, auction_end_time }
});

es.addEventListener("auction_extended", (e) => {
  const data = JSON.parse(e.data);
  // { product_id, auction_end_time }
});

es.addEventListener("auction_closed", (e) => {
  const data = JSON.parse(e.data);
  // { product_id, auction_status, winner_id, highest_bid, bought_now?: boolean }
});
```

---

## 3. Shopping Cart (Buyer Only)

### 3.1 Get Cart — `GET /api/v1/cart`
**Response (`200 OK`):**
```json
{
  "items": [
    {
      "id": "uuid",
      "product_id": "uuid",
      "title": "Mechanical Keyboard",
      "primary_image_url": "https://...",
      "unit_price": "150.00",
      "quantity": 2,
      "line_total": "300.00",
      "available_stock": 5,
      "listing_type": "FIXED_PRICE"
    }
  ],
  "subtotal": "300.00",
  "total_items": 2
}
```

### 3.2 Add Item — `POST /api/v1/cart/items`
- `FIXED_PRICE`: increments quantity if already in cart; checks `total_qty <= stock`.
- `AUCTION`: rejected with `400` ("place a bid instead").
- `AUCTION_WITH_BUY_NOW`: allowed only with `quantity: 1` while `auction_status == "ACTIVE"` and `buy_now_price` is set.

**Request:**
```json
{
  "product_id": "uuid",
  "quantity": 1
}
```
Returns `201 Created` with full `CartResponse`.

### 3.3 Update Quantity — `PATCH /api/v1/cart/items/{item_id}`
**Request:**
```json
{
  "quantity": 3
}
```
- If `quantity <= 0`, removes the item from cart.
- Returns `200 OK` with updated `CartResponse`.

### 3.4 Remove Item — `DELETE /api/v1/cart/items/{item_id}`
- Returns `200 OK` with updated `CartResponse`.

---

## 4. Cart Checkout (`FIXED_PRICE` & `AUCTION_WITH_BUY_NOW`)

### `POST /api/v1/checkout`
Processes the entire cart in a single PostgreSQL transaction:
- Locks products cleanly (`UPDATE ... WHERE stock >= qty` for `FIXED_PRICE`, `SELECT ... FOR UPDATE` for `AUCTION_WITH_BUY_NOW`).
- For `AUCTION_WITH_BUY_NOW`, sets `stock = 0`, `auction_status = "BOUGHT_NOW"`, `winner_id = current_user.id`, and emits `auction_closed` SSE event.
- Snapshots `unit_price` into `OrderItem` and clears the cart.

**Request:**
```json
{
  "payment_method": "MOCK_CARD",
  "simulate_failure": false
}
```
- `payment_method`: `"MOCK_CARD"` | `"MOCK_UPI"`
- `simulate_failure`: optional boolean for testing `402 Payment Required`.

**Response (`201 Created`):**
```json
{
  "id": "uuid",
  "user_id": "uuid",
  "won_product_id": null,
  "order_type": "CART",
  "status": "PAID",
  "payment_method": "MOCK_CARD",
  "payment_reference": "MOCK-7c9e6679-7425-40de-944b-e07fc1f90ae7",
  "total_amount": "300.00",
  "items": [
    {
      "id": "uuid",
      "product_id": "uuid",
      "product_title": "Mechanical Keyboard",
      "quantity": 2,
      "unit_price": "150.00",
      "line_total": "300.00",
      "created_at": "2026-12-08T10:05:00Z"
    }
  ],
  "created_at": "2026-12-08T10:05:00Z"
}
```
*(Note: If cart contains a Buy Now item, `order_type` is `"BUY_NOW"`.)*

**Error Codes:**
- `400`: Cart is empty.
- `402`: Mocked payment failed (`simulate_failure: true`).
- `409`: Out of stock or Buy Now item no longer available.

---

## 5. My Wins & "Pay Now"

### 5.1 List Won Auctions — `GET /api/v1/products/my-wins`
- Returns `ProductResponse[]` where `winner_id == current_user.id` and `auction_status IN ("SOLD", "BOUGHT_NOW")`.
- Use `product.is_paid` to render either **"Pay Now"** (`is_paid === false`) or **"Paid"** (`is_paid === true`).

### 5.2 Pay for Won Auction — `POST /api/v1/products/{product_id}/pay`
- Locks product row with `FOR UPDATE`.
- Validates `auction_status == "SOLD"`, `winner_id == current_user.id` (`403` otherwise), and `is_paid == false` (`409` if already paid).
- Marks `is_paid = true` and creates an `Order` (`order_type: "AUCTION_WIN"`, `won_product_id: product_id`, `total_amount: highest_bid`).

**Request:**
```json
{
  "payment_method": "MOCK_UPI",
  "simulate_failure": false
}
```
Returns `201 Created` with `OrderResponse`.

---

## 6. Order History

### 6.1 List Orders — `GET /api/v1/orders?page=1&page_size=20`
Returns `OrderListResponse` (`items`, `total`, `page`, `page_size`, `total_pages`) sorted by `created_at DESC`.

### 6.2 Get Single Order — `GET /api/v1/orders/{order_id}`
Returns `OrderResponse` (`403` if order belongs to another user, `404` if not found).

---

## 7. TypeScript API Client Snippet

```ts
export async function apiFetch<T>(
  path: string,
  token: string,
  init: RequestInit = {}
): Promise<T> {
  const res = await fetch(`${import.meta.env.VITE_API_URL}/api/v1${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
      ...(init.headers ?? {}),
    },
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || "Request failed");
  }
  return res.json() as Promise<T>;
}

// Examples:
export const placeBid = (productId: string, amount: string, token: string) =>
  apiFetch(`/products/${productId}/bids`, token, {
    method: "POST",
    body: JSON.stringify({ amount }),
  });

export const getBidHistory = (productId: string) =>
  fetch(`${import.meta.env.VITE_API_URL}/api/v1/products/${productId}/bids`).then((r) => r.json());

export const getCart = (token: string) => apiFetch("/cart", token);

export const addToCart = (productId: string, quantity: number, token: string) =>
  apiFetch("/cart/items", token, {
    method: "POST",
    body: JSON.stringify({ product_id: productId, quantity }),
  });

export const checkoutCart = (
  paymentMethod: "MOCK_CARD" | "MOCK_UPI",
  token: string
) =>
  apiFetch("/checkout", token, {
    method: "POST",
    body: JSON.stringify({ payment_method: paymentMethod }),
  });

export const getMyWins = (token: string) => apiFetch("/products/my-wins", token);

export const payWonAuction = (
  productId: string,
  paymentMethod: "MOCK_CARD" | "MOCK_UPI",
  token: string
) =>
  apiFetch(`/products/${productId}/pay`, token, {
    method: "POST",
    body: JSON.stringify({ payment_method: paymentMethod }),
  });

export const getOrders = (token: string, page = 1, pageSize = 20) =>
  apiFetch(`/orders?page=${page}&page_size=${pageSize}`, token);
```

