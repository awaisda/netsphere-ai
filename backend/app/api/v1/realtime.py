"""WebSocket endpoint for real-time dashboard events.

Clients connect to ``/api/v1/ws`` and send ``{"type": "auth", "token": "<access
token>"}`` as the first message (browsers cannot set an Authorization header on
WebSocket upgrades, and a query-string token would leak into access logs;
``?token=`` is still accepted for simple clients). The server pushes events such as
``diagnostic.completed``, ``automation.completed``, ``alert.*``,
``security.alert.*``, ``simulation.status`` and ``cloud.synced`` as
``{"type", "data", "timestamp"}`` JSON messages, plus periodic heartbeats.
Clients may send ``{"type": "ping"}`` and receive ``{"type": "pong"}``.
"""
import asyncio
import json
from uuid import UUID

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect, status

from app.core.config import settings
from app.core.database import db_manager
from app.core.security import decode_token
from app.core.websocket import manager
from app.models import User

router = APIRouter(tags=["Realtime"])


async def _authenticate(token: str | None) -> UUID | None:
    if not token:
        return None
    try:
        payload = decode_token(token)
    except ValueError:
        return None
    if payload.type != "access":
        return None
    user_id = UUID(payload.sub)
    async with db_manager.session() as db:
        user = await db.get(User, user_id)
        if user is None or not user.is_active:
            return None
    return user_id


@router.websocket("/ws")
async def realtime_events(websocket: WebSocket, token: str | None = Query(default=None)):
    if token:
        # Legacy: token in the query string (ends up in access logs; prefer the message).
        user_id = await _authenticate(token)
        if user_id is None:
            await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
            return
        await manager.connect(websocket, user_id)
    else:
        # Preferred: accept, then require {"type": "auth", "token": "..."} within 10s.
        await websocket.accept()
        user_id = None
        try:
            raw = await asyncio.wait_for(websocket.receive_text(), timeout=10)
            message = json.loads(raw)
            if isinstance(message, dict) and message.get("type") == "auth":
                user_id = await _authenticate(message.get("token"))
        except (asyncio.TimeoutError, ValueError, WebSocketDisconnect):
            user_id = None
        if user_id is None:
            await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
            return
        await manager.register(websocket, user_id)

    await manager.send_personal(websocket, {"type": "connected", "data": {"user_id": str(user_id)}})
    try:
        while True:
            try:
                raw = await asyncio.wait_for(websocket.receive_text(), timeout=settings.WS_HEARTBEAT_SECONDS)
            except asyncio.TimeoutError:
                await manager.send_personal(websocket, {"type": "heartbeat"})
                continue
            try:
                message = json.loads(raw)
            except ValueError:
                continue
            if isinstance(message, dict) and message.get("type") == "ping":
                await manager.send_personal(websocket, {"type": "pong"})
    except WebSocketDisconnect:
        pass
    finally:
        await manager.disconnect(websocket)
