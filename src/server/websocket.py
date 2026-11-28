"""Fault-tolerant WebSocket connection manager and live event broadcaster."""

import logging
from typing import Any

from fastapi import WebSocket

from src.server.schemas import WebSocketEvent, WebSocketEventType
from src.storage.db import utc_now_iso

logger = logging.getLogger(__name__)


class WebSocketConnectionManager:
    """Tracks `/ws/feed` subscribers and broadcasts pipeline events safely."""

    def __init__(self) -> None:
        self._connections: set[WebSocket] = set()

    @property
    def active_count(self) -> int:
        """Return number of currently connected WebSocket subscribers."""
        return len(self._connections)

    async def connect(self, websocket: WebSocket) -> None:
        """Accept a new WebSocket client and emit an initial `CONNECTED` event."""
        await websocket.accept()
        self._connections.add(websocket)
        welcome = WebSocketEvent(
            event="CONNECTED",
            timestamp=utc_now_iso(),
            data={"active_clients": self.active_count},
        )
        await websocket.send_text(welcome.model_dump_json())

    def disconnect(self, websocket: WebSocket) -> None:
        """Remove a disconnected or dead WebSocket client idempotently."""
        self._connections.discard(websocket)

    async def send_heartbeat(self, websocket: WebSocket) -> None:
        """Reply to a client keepalive ping with a `HEARTBEAT` frame."""
        frame = WebSocketEvent(
            event="HEARTBEAT",
            timestamp=utc_now_iso(),
            data={"active_clients": self.active_count},
        )
        await websocket.send_text(frame.model_dump_json())

    async def broadcast(self, event: WebSocketEventType, data: dict[str, Any]) -> int:
        """Broadcast an event to all subscribers, pruning dead sockets gracefully."""
        if not self._connections:
            return 0

        payload = WebSocketEvent(
            event=event,
            timestamp=utc_now_iso(),
            data=data,
        ).model_dump_json()

        delivered = 0
        stale: list[WebSocket] = []
        for ws in list(self._connections):
            try:
                await ws.send_text(payload)
                delivered += 1
            except Exception as exc:
                logger.debug("Pruning disconnected WebSocket client (%s)", exc)
                stale.append(ws)

        for dead_ws in stale:
            self._connections.discard(dead_ws)

        return delivered
