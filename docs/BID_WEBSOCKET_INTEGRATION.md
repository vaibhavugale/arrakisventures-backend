# Frontend WebSocket Integration Guide: Live Bid & Auction Updates

Use this WebSocket endpoint to receive real-time notifications whenever a bid is placed, an auction is extended (anti-sniping), or an auction closes / is bought now, so the frontend can immediately refresh bid data.

---

## 1. WebSocket Endpoint

- **URL:** `ws://<HOST>/api/v1/products/{product_id}/ws` (or `wss://` in production)
- **Auth:** Public (no token required to subscribe to live auction updates).

---

## 2. Message Format

Every message sent by the server is a JSON string with `{ "event": string, "data": object }`:

### `bid_placed`
Emitted when a buyer places a valid bid (`POST /api/v1/products/{product_id}/bids`):
```json
{
  "event": "bid_placed",
  "data": {
    "product_id": "uuid",
    "highest_bid": "550.00",
    "bidder_name": "R***l",
    "auction_end_time": "2026-12-08T12:00:00+00:00"
  }
}
```

### `auction_extended`
Emitted when a bid arrives in the final 2 minutes and anti-sniping extends `auction_end_time` by +2 minutes:
```json
{
  "event": "auction_extended",
  "data": {
    "product_id": "uuid",
    "auction_end_time": "2026-12-08T12:02:00+00:00"
  }
}
```

### `auction_closed`
Emitted when the auction closes (`POST /api/v1/products/{product_id}/close`) or is purchased via Buy Now (`POST /api/v1/checkout`):
```json
{
  "event": "auction_closed",
  "data": {
    "product_id": "uuid",
    "auction_status": "SOLD",
    "winner_id": "uuid",
    "highest_bid": "550.00",
    "bought_now": false
  }
}
```

---

## 3. React / TypeScript Hook Example

```ts
import { useEffect } from "react";

interface AuctionWsMessage {
  event: "bid_placed" | "auction_extended" | "auction_closed";
  data: {
    product_id: string;
    highest_bid?: string;
    bidder_name?: string;
    auction_end_time?: string;
    auction_status?: string;
    winner_id?: string | null;
    bought_now?: boolean;
  };
}

export function useAuctionBidSocket(
  productId: string | undefined,
  onRefreshBids: () => void
) {
  useEffect(() => {
    if (!productId) return;

    const apiBase = import.meta.env.VITE_API_URL || "http://localhost:8000";
    const wsBase = apiBase.replace(/^http/, "ws");
    const ws = new WebSocket(`${wsBase}/api/v1/products/${productId}/ws`);

    ws.onmessage = (event) => {
      try {
        const msg = JSON.parse(event.data) as AuctionWsMessage;
        if (
          msg.event === "bid_placed" ||
          msg.event === "auction_extended" ||
          msg.event === "auction_closed"
        ) {
          // Re-fetch GET /api/v1/products/{productId}/bids and/or product details
          onRefreshBids();
        }
      } catch {
        // Ignore malformed messages
      }
    };

    return () => {
      ws.close();
    };
  }, [productId, onRefreshBids]);
}
```

### Usage in Product Detail Component
```tsx
const refreshBidData = useCallback(async () => {
  const res = await fetch(`${API_BASE}/api/v1/products/${productId}/bids`);
  const data = await res.json();
  setBidHistory(data);
}, [productId]);

useAuctionBidSocket(productId, refreshBidData);
```

