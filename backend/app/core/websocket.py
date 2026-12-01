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

from app.core.permissions import has_permission

logger = logging.getLogger(__name__)

# Event prefix -> the resource a client needs `read` on to receive it.
EVENT_RESOURCES = {
    "alert": "monitoring", "security": "security", "diagnostic": "diagnostics",
    "automation": "automation", "simulation": "simulation", "cloud": "cloud",
    "ai": "ai", "node": "topology", "topology": "topology", "config": "topology",
}


def can_receive(permissions: Dict[str, Any], event: str) -> bool:
    """Fail closed: an event with an unknown prefix goes to full-access (superuser) clients only."""
    resource = EVENT_RESOURCES.get(event.split(".", 1)[0])
    if resource is None:
        return "*" in permissions.get("*", [])
    return has_permission(permissions, resource, "read")


class ConnectionManager:
    def __init__(self) -> None:
        self._connections: Dict[WebSocket, Dict[str, Any]] = {}
        self._lock = asyncio.Lock()

    @property
    def connection_count(self) -> int:
        return len(self._connections)

    async def connect(
        self, websocket: WebSocket, user_id: Optional[UUID] = None, permissions: Optional[Dict[str, Any]] = None,
        tenant_id: Optional[UUID] = None,
    ) -> None:
        await websocket.accept()
        await self.register(websocket, user_id, permissions, tenant_id)

    async def register(
        self, websocket: WebSocket, user_id: Optional[UUID] = None, permissions: Optional[Dict[str, Any]] = None,
        tenant_id: Optional[UUID] = None,
    ) -> None:
        """Track an already-accepted socket (used after message-based auth)."""
        async with self._lock:
            self._connections[websocket] = {"user_id": user_id, "permissions": permissions or {}, "tenant_id": tenant_id, "connected_at": datetime.now(timezone.utc)}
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
        for websocket, info in list(self._connections.items()):
            if info.get("tenant_id") is not None or not can_receive(info["permissions"], event):
                continue  # tenant users: events are not tenant-addressed yet, so they get none
            try:
                await websocket.send_text(encoded)
            except Exception:
                dead.append(websocket)
        for websocket in dead:
            await self.disconnect(websocket)


manager = ConnectionManager()


async def broadcast_event(event: str, data: Any) -> None:
    await manager.broadcast(event, data)
