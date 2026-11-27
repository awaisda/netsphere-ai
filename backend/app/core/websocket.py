"""In-process WebSocket connection manager.

Publishes real-time events (alerts, node status, metrics, diagnostics,
simulation updates) to authenticated dashboard clients. The manager is
deliberately stateful per process; for a multi-worker deployment each worker
receives its own database-driven updates, and Redis fan-out can be layered on
top by subscribing `broadcast` to a pub/sub channel.
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Set
from uuid import UUID

from fastapi import WebSocket

logger = logging.getLogger(__name__)


class ConnectionManager:
    def __init__(self) -> None:
        self._connections: Dict[WebSocket, Dict[str, Any]] = {}
        self._lock = asyncio.Lock()

    @property
    def connection_count(self) -> int:
        return len(self._connections)

    async def connect(
        self, websocket: WebSocket, user_id: Optional[UUID] = None
    ) -> None:
        await websocket.accept()
        await self.register(websocket, user_id)

    async def register(self, websocket: WebSocket, user_id: Optional[UUID] = None) -> None:
        """Track an already-accepted socket (used after message-based auth)."""
        async with self._lock:
            self._connections[websocket] = {"user_id": user_id, "connected_at": datetime.now(timezone.utc)}
        logger.info("WebSocket connected (user=%s, total=%d)", user_id, self.connection_count)

    async def disconnect(self, websocket: WebSocket) -> None:
        async with self._lock:
            self._connections.pop(websocket, None)
        logger.info("WebSocket disconnected (total=%d)", self.connection_count)

    async def send_personal(self, websocket: WebSocket, payload: Dict[str, Any]) -> None:
        try:
            await websocket.send_json(payload)
        except Exception:
            await self.disconnect(websocket)

    async def broadcast(self, event: str, data: Any) -> None:
        """Send an event to every connected client, pruning dead sockets."""
        if not self._connections:
            return
        message = {
            "type": event,
            "data": data,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        encoded = json.dumps(message, default=str)
        dead: list[WebSocket] = []
        for websocket in list(self._connections):
            try:
                await websocket.send_text(encoded)
            except Exception:
                dead.append(websocket)
        for websocket in dead:
            await self.disconnect(websocket)


manager = ConnectionManager()


async def broadcast_event(event: str, data: Any) -> None:
    await manager.broadcast(event, data)
