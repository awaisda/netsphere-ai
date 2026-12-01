"""MCP (Model Context Protocol) server for NetSphere.

Lets external AI clients (Claude, VS Code/Copilot, Cursor, ...) use the same tools
as the built-in assistant over streamable HTTP at ``/mcp``.

Auth: every request must carry ``Authorization: Bearer <access token or API key>``
or ``X-API-Key: <API key>``. Each user only sees the tools their role permits, and
state-changing tools are queued in the approval list (Assistant page in the UI)
instead of running, exactly like chat.
"""
from __future__ import annotations

import json
import logging
from typing import Any, Optional
from uuid import UUID

import mcp.types as types
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from sqlalchemy import select
from starlette.responses import JSONResponse

from app.core.config import settings
from app.core.database import db_manager
from app.core.permissions import load_permissions
from app.core.security import decode_token, verify_api_key

logger = logging.getLogger(__name__)

INSTRUCTIONS = (
    "NetSphere network operations tools: topology, IPAM, monitoring, security, diagnostics, "
    "cloud inventory and automation. Read tools return live data. Tools marked as requiring "
    "approval only queue a change request for a human to approve in NetSphere."
)


async def authenticate_headers(headers: Any) -> Optional[UUID]:
    """Resolve the user from a Bearer JWT, a Bearer API key, or an X-API-Key header."""
    user_id, _ = await authenticate_with_scopes(headers)
    return user_id


async def authenticate_with_scopes(headers: Any):
    """(user_id, api_key_scopes or None for a JWT session); (None, None) if invalid."""
    from app.core.permissions import normalize_scopes

    scopes = None
    from datetime import datetime, timezone

    from app.models import APIKey, User

    authorization = headers.get("authorization") or ""
    token = authorization[7:].strip() if authorization.lower().startswith("bearer ") else None
    api_key = headers.get("x-api-key") or (token if token and token.startswith("nsk_") else None)

    user_id: Optional[UUID] = None
    async with db_manager.session() as db:
        if api_key:
            record = (await db.execute(select(APIKey).where(APIKey.key_prefix == api_key[:12]))).scalars().first()
            if record and verify_api_key(api_key, record.key_hash):
                now = datetime.now(timezone.utc)
                if record.expires_at is None or record.expires_at > now:
                    record.last_used_at = now
                    user_id = record.user_id
                    scopes = normalize_scopes(record.scopes)
        elif token:
            try:
                payload = decode_token(token)
                if payload.type == "access":
                    user_id = UUID(payload.sub)
            except ValueError:
                user_id = None
        if user_id is not None:
            user = await db.get(User, user_id)
            if user is None or not user.is_active:
                user_id = None
    return user_id, scopes


from app.core.tenancy import current_tenant_id  # noqa: E402


async def _user_from_context(ctx: Any):
    from app.models import User

    request = getattr(ctx, "request", None)
    if request is None:
        raise PermissionError("Missing HTTP request context")
    user_id, scopes = await authenticate_with_scopes(request.headers)
    if user_id is None:
        raise PermissionError("Authentication required")
    return user_id, scopes


async def _list_tools(ctx: Any, params: Any) -> types.ListToolsResult:
    from app.models import User
    from app.services.ai_assistant import allowed_specs

    user_id, scopes = await _user_from_context(ctx)
    async with db_manager.session() as db:
        user = await db.get(User, user_id)
        current_tenant_id.set(user.tenant_id)
        permissions = await load_permissions(db, user, scopes=scopes)
    tools = []
    for spec in allowed_specs(permissions):
        description = spec.description
        if spec.requires_approval:
            description += " (Creates an approval request; a NetSphere user must approve it.)"
        tools.append(
            types.Tool(
                name=spec.name,
                description=description,
                input_schema=spec.parameters,
                annotations=types.ToolAnnotations(
                    read_only_hint=not spec.requires_approval and spec.permission[1] == "read",
                    destructive_hint=spec.is_destructive,
                    open_world_hint=spec.name == "run_diagnostic",
                ),
            )
        )
    return types.ListToolsResult(tools=tools)


async def _call_tool(ctx: Any, params: types.CallToolRequestParams) -> types.CallToolResult:
    from app.models import User
    from app.services.ai_assistant import execute_tool

    user_id, scopes = await _user_from_context(ctx)
    async with db_manager.session() as db:
        user = await db.get(User, user_id)
        current_tenant_id.set(user.tenant_id)  # MCP calls are tenant-scoped like HTTP ones
        permissions = await load_permissions(db, user, scopes=scopes)
        result = await execute_tool(
            db, user, params.name, dict(params.arguments or {}), permissions=permissions, source="mcp"
        )
    payload = json.loads(json.dumps(result, default=str))
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=json.dumps(payload, indent=2))],
        structured_content=payload if isinstance(payload, dict) else {"result": payload},
        is_error=isinstance(payload, dict) and "error" in payload,
    )


server = Server(
    "netsphere",
    version=settings.APP_VERSION,
    title="NetSphere AI",
    instructions=INSTRUCTIONS,
    on_list_tools=_list_tools,
    on_call_tool=_call_tool,
)

# Stateless + JSON responses: every request is independent, so any API worker can
# serve it (no sticky sessions needed when scaling horizontally).
session_manager = StreamableHTTPSessionManager(app=server, stateless=True, json_response=True)


class MCPEndpoint:
    """ASGI endpoint: rejects unauthenticated calls before the MCP transport runs."""

    async def __call__(self, scope, receive, send) -> None:
        from starlette.requests import Request

        if scope["type"] == "http":
            user_id = await authenticate_headers(Request(scope).headers)
            if user_id is None:
                response = JSONResponse(
                    {"detail": "Authentication required (Bearer token or X-API-Key)", "code": "UNAUTHORIZED"},
                    status_code=401,
                    headers={"WWW-Authenticate": "Bearer"},
                )
                await response(scope, receive, send)
                return
        await session_manager.handle_request(scope, receive, send)
