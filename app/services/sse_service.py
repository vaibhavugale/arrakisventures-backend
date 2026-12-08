import asyncio
from collections import defaultdict
from collections.abc import AsyncIterator
import json
from typing import Any
import uuid

from fastapi import WebSocket


class AuctionWebSocketManager:
    """In-memory connection manager for live auction WebSocket subscribers."""

    def __init__(self) -> None:
        self._connections: dict[uuid.UUID, set[WebSocket]] = defaultdict(set)

    async def connect(self, product_id: uuid.UUID, websocket: WebSocket) -> None:
        """Accept and register a WebSocket connection for a product auction."""
        await websocket.accept()
        self._connections[product_id].add(websocket)

    def disconnect(self, product_id: uuid.UUID, websocket: WebSocket) -> None:
        """Remove a disconnected WebSocket from the product room."""
        self._connections[product_id].discard(websocket)
        if not self._connections[product_id]:
            self._connections.pop(product_id, None)

    async def broadcast(
        self,
        product_id: uuid.UUID,
        event_type: str,
        payload: dict[str, Any],
    ) -> None:
        """Send a JSON event message to all WebSocket clients watching a product."""
        sockets = list(self._connections.get(product_id, ()))
        if not sockets:
            return
        message = json.dumps({"event": event_type.lower(), "data": payload}, default=str)
        for ws in sockets:
            try:
                await ws.send_text(message)
            except Exception:  # noqa: BLE001
                self.disconnect(product_id, ws)


class AuctionSSEBroker:
    """In-memory pub/sub broker for broadcasting real-time auction SSE & WS events."""

    def __init__(self) -> None:
        self._subscribers: dict[uuid.UUID, set[asyncio.Queue[str]]] = defaultdict(set)

    async def publish(
        self,
        auction_id: uuid.UUID,
        event_type: str,
        payload: dict[str, Any],
    ) -> None:
        """Broadcast an event to all active SSE and WebSocket viewers of an auction."""
        queues = list(self._subscribers.get(auction_id, ()))
        if queues:
            message = f"event: {event_type}\ndata: {json.dumps(payload, default=str)}\n\n"
            for queue in queues:
                await queue.put(message)
        await auction_ws_manager.broadcast(auction_id, event_type, payload)

    async def subscribe(self, auction_id: uuid.UUID) -> AsyncIterator[str]:
        """Yield SSE-formatted event strings for a given auction."""
        queue: asyncio.Queue[str] = asyncio.Queue()
        self._subscribers[auction_id].add(queue)
        try:
            while True:
                yield await queue.get()
        finally:
            self._subscribers[auction_id].discard(queue)
            if not self._subscribers[auction_id]:
                self._subscribers.pop(auction_id, None)


auction_ws_manager = AuctionWebSocketManager()
auction_sse_broker = AuctionSSEBroker()
