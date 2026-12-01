"""Role-permission evaluation shared by route guards, AI tools and the MCP server.

Effective permissions = what the user's roles allow ∩ what the API key's scopes
allow (when the request is authenticated with an API key). Scopes are
`resource:action` strings: `topology:read`, `ipam:write`, `*:read`, `*:*`.
"""
from __future__ import annotations

import re
from contextvars import ContextVar
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

Permissions = Dict[str, List[str]]

RESOURCES = (
    "topology", "ipam", "monitoring", "security", "diagnostics", "simulation",
    "automation", "cloud", "ai", "users", "audit",
)
ACTIONS = ("read", "write")
SCOPE_PATTERN = re.compile(r"^(\*|[a-z_]+):(\*|read|write)$")
# Keys created before scopes were enforced (empty list) are read-only.
LEGACY_SCOPES = ["*:read"]

# Scopes of the API key authenticating the current request; None = interactive session.
# Set (and reset) on every authenticated request in app.api.deps.get_current_user_id.
current_api_key_scopes: ContextVar[Optional[List[str]]] = ContextVar("current_api_key_scopes", default=None)


def normalize_scopes(scopes: Optional[List[str]]) -> List[str]:
    return list(scopes) if scopes else list(LEGACY_SCOPES)


def scope_allows(scopes: List[str], resource: str, action: str) -> bool:
    for scope in scopes:
        scope_resource, _, scope_action = scope.partition(":")
        if scope_resource in ("*", resource) and scope_action in ("*", action):
            return True
    return False


def has_permission(permissions: Permissions, resource: str, action: str) -> bool:
    """True when `permissions` grants `action` on `resource` (with `*` wildcards)."""
    if "*" in permissions.get("*", []):
        return True
    actions = permissions.get(resource, [])
    if action in actions or "*" in actions:
        return True
    return action in permissions.get("*", [])


def restrict_to_scopes(permissions: Permissions, scopes: List[str]) -> Permissions:
    """Concrete `resource -> [actions]` allowed by both the roles and the key scopes."""
    restricted: Permissions = {}
    for resource in RESOURCES:
        allowed = [a for a in ACTIONS if has_permission(permissions, resource, a) and scope_allows(scopes, resource, a)]
        if allowed:
            restricted[resource] = allowed
    return restricted


async def load_permissions(db: AsyncSession, user: Any, scopes: Optional[List[str]] = None) -> Permissions:
    """Merge the permissions of all the user's roles (superusers: everything), then
    restrict to the API-key scopes of the current request, if any."""
    from app.models import Role, UserRole

    tenant_user = getattr(user, "tenant_id", None) is not None
    if getattr(user, "is_superuser", False) and not tenant_user:
        merged_permissions: Permissions = {"*": ["*"]}
    else:
        result = await db.execute(
            select(Role.permissions).join(UserRole, UserRole.role_id == Role.id).where(UserRole.user_id == user.id)
        )
        merged: Dict[str, set] = {}
        for role_permissions in result.scalars().all():
            for resource, actions in (role_permissions or {}).items():
                merged.setdefault(resource, set()).update(actions)
        merged_permissions = {resource: sorted(actions) for resource, actions in merged.items()}
        if tenant_user:  # modules that are not tenant-aware yet are off limits, never shown unfiltered
            from app.core.tenancy import TENANT_RESOURCES

            merged_permissions = {r: a for r, a in merged_permissions.items() if r in TENANT_RESOURCES}

    if scopes is None:
        scopes = current_api_key_scopes.get()
    if scopes is not None:
        return restrict_to_scopes(merged_permissions, normalize_scopes(scopes))
    return merged_permissions


def route_scope(path: str, method: str) -> tuple[str, str]:
    """Map an /api/v1 request to the (resource, action) an API key needs for it."""
    parts = [p for p in path.split("/") if p]
    segment = parts[2] if len(parts) > 2 and parts[:2] == ["api", "v1"] else (parts[0] if parts else "")
    resource = {"auth": "users"}.get(segment, segment)
    action = "read" if method.upper() in ("GET", "HEAD", "OPTIONS") else "write"
    return resource, action
