"""Role-permission evaluation shared by route guards, AI tools and the MCP server."""
from __future__ import annotations

from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

Permissions = Dict[str, List[str]]


def has_permission(permissions: Permissions, resource: str, action: str) -> bool:
    """True when `permissions` grants `action` on `resource` (with `*` wildcards)."""
    if "*" in permissions.get("*", []):
        return True
    actions = permissions.get(resource, [])
    if action in actions or "*" in actions:
        return True
    return action in permissions.get("*", [])


async def load_permissions(db: AsyncSession, user: Any) -> Permissions:
    """Merge the permissions of all the user's roles; superusers get everything."""
    from app.models import Role, UserRole

    if getattr(user, "is_superuser", False):
        return {"*": ["*"]}
    result = await db.execute(
        select(Role.permissions).join(UserRole, UserRole.role_id == Role.id).where(UserRole.user_id == user.id)
    )
    merged: Dict[str, set] = {}
    for role_permissions in result.scalars().all():
        for resource, actions in (role_permissions or {}).items():
            merged.setdefault(resource, set()).update(actions)
    return {resource: sorted(actions) for resource, actions in merged.items()}
