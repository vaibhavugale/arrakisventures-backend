import uuid

from fastapi.testclient import TestClient
import pytest

from app.main import app
from app.services.sse_service import auction_sse_broker


@pytest.mark.asyncio
async def test_websocket_receives_bid_placed_event() -> None:
    """Connected WebSocket client receives bid_placed JSON payload."""
    product_id = uuid.uuid4()
    with TestClient(app) as client:
        with client.websocket_connect(f"/api/v1/products/{product_id}/ws") as ws:
            await auction_sse_broker.publish(
                product_id,
                "bid_placed",
                {
                    "product_id": str(product_id),
                    "highest_bid": "550.00",
                    "bidder_name": "R***l",
                },
            )
            msg = ws.receive_json()
            assert msg["event"] == "bid_placed"
            assert msg["data"]["product_id"] == str(product_id)
            assert msg["data"]["highest_bid"] == "550.00"
            assert msg["data"]["bidder_name"] == "R***l"

