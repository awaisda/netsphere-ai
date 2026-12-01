from datetime import datetime, timezone
from typing import Optional, List, Dict, Any
from uuid import UUID
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials, APIKeyHeader
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.core.database import get_db
from app.core.security import decode_token, TokenPayload, verify_api_key
from app.core.exceptions import UnauthorizedError, ForbiddenError
from app.core.config import settings
from app.core.permissions import (
    current_api_key_scopes,
    has_permission,
    load_permissions,
    normalize_scopes,
    route_scope,
    scope_allows,
)
from app.models import User, UserRole, Role, Session as SessionModel, APIKey
import logging
from app.core.tenancy import current_tenant_id
import time

logger = logging.getLogger(__name__)

security = HTTPBearer(auto_error=False)
api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


async def get_current_user_id(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
    api_key: Optional[str] = Depends(api_key_header),
    db: AsyncSession = Depends(get_db),
) -> UUID:
    """Extract and validate user ID from JWT token or API key."""
    # Reset per request: keep-alive connections can reuse the same task/context.
    current_api_key_scopes.set(None)
    current_tenant_id.set(None)
    if credentials:
        try:
            token_payload = decode_token(credentials.credentials)
            if token_payload.type != "access":
                raise UnauthorizedError("Invalid token type")
            request.state.credential_type = "session"
            request.state.token_payload = token_payload
            request.state.user_id = UUID(token_payload.sub)
            return request.state.user_id
        except ValueError as e:
            raise UnauthorizedError(str(e))
    
    if api_key:
        api_key_obj = await db.execute(
            select(APIKey).where(APIKey.key_prefix == api_key[:12])
        )
        api_key_obj = api_key_obj.scalar_one_or_none()
        if api_key_obj and verify_api_key(api_key, api_key_obj.key_hash):
            now = datetime.now(timezone.utc)
            if api_key_obj.expires_at and api_key_obj.expires_at <= now:
                raise UnauthorizedError("API key has expired")
            scopes = normalize_scopes(api_key_obj.scopes)
            resource, action = route_scope(request.url.path, request.method)
            if not scope_allows(scopes, resource, action):
                raise ForbiddenError(
                    f"API key scope does not allow {resource}:{action}", code="API_KEY_SCOPE_DENIED"
                )
            api_key_obj.last_used_at = now
            request.state.credential_type = "api_key"
            request.state.api_key_scopes = scopes
            current_api_key_scopes.set(scopes)
            request.state.user_id = api_key_obj.user_id
            return api_key_obj.user_id
        raise UnauthorizedError("Invalid API key")
    
    raise UnauthorizedError("Authentication required")


async def get_current_user(
    request: Request,
    user_id: UUID = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
) -> User:
    """Get current user object."""
    user = await db.get(User, user_id)
    if not user:
        raise UnauthorizedError("User not found")
    if not user.is_active:
        raise ForbiddenError("User account is disabled")
    if user.tenant_id is not None:
        # Many read endpoints only require "logged in", so tenant users are fenced centrally:
        # only tenant-aware modules, their own profile and login/session endpoints.
        from app.core.tenancy import TENANT_RESOURCES

        resource, _ = route_scope(request.url.path, request.method)
        path = request.url.path
        own_profile = path.startswith("/api/v1/auth") or path.startswith("/api/v1/users/me")
        if resource not in TENANT_RESOURCES and not own_profile:
            raise ForbiddenError("This module is not available to tenant users", code="TENANT_MODULE_DENIED")
    current_tenant_id.set(user.tenant_id)  # every later query in this request is tenant-scoped
    return user


async def get_current_active_user(
    current_user: User = Depends(get_current_user),
) -> User:
    """Ensure user is active."""
    if not current_user.is_active:
        raise ForbiddenError("Inactive user")
    return current_user


async def get_current_superuser(
    current_user: User = Depends(get_current_active_user),
) -> User:
    """Ensure user is superuser."""
    if not current_user.is_superuser:
        raise ForbiddenError("Superuser privileges required")
    return current_user


async def get_user_roles(
    user_id: UUID = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
) -> List[str]:
    """Get user's role names."""
    result = await db.execute(
        select(Role.name)
        .join(UserRole, UserRole.role_id == Role.id)
        .where(UserRole.user_id == user_id)
    )
    return list(result.scalars().all())


async def get_user_permissions(
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, List[str]]:
    """Effective permissions: roles (superuser = all) restricted by API-key scopes."""
    return await load_permissions(db, current_user)


def require_permission(resource: str, action: str):
    """Dependency that checks a permission and returns the current user.

    Routes use it as ``current_user = Depends(require_permission(...))`` and then
    read ``current_user.id``, so it must return the User, not None.
    """
    async def permission_checker(
        current_user: User = Depends(get_current_active_user),
        permissions: Dict[str, List[str]] = Depends(get_user_permissions),
    ) -> User:
        # Superusers already get {"*": ["*"]}, narrowed by API-key scopes if any.
        if has_permission(permissions, resource, action):
            return current_user
        raise ForbiddenError(f"Permission denied: {resource}.{action}")
    return permission_checker


APPROVAL_MFA_MAX_AGE_SECONDS = 15 * 60


async def require_human_session(
    request: Request,
    current_user: User = Depends(get_current_active_user),
) -> User:
    """Only an interactive login session may decide on approvals: never an API key
    (which is what MCP clients and other automated callers hold)."""
    if getattr(request.state, "credential_type", None) != "session":
        raise ForbiddenError(
            "Approvals require a signed-in user session; API keys and MCP clients cannot approve.",
            code="HUMAN_SESSION_REQUIRED",
        )
    return current_user


async def require_fresh_mfa_session(
    request: Request,
    current_user: User = Depends(require_human_session),
) -> User:
    """Human session that completed MFA within the last 15 minutes."""
    if not current_user.mfa_enabled:
        raise ForbiddenError("Enable MFA on your account before approving changes.", code="MFA_NOT_ENABLED")
    payload = getattr(request.state, "token_payload", None)
    now = int(time.time())
    if (
        payload is None
        or "otp" not in (payload.amr or [])
        or not payload.auth_time
        or now - payload.auth_time > APPROVAL_MFA_MAX_AGE_SECONDS
    ):
        raise ForbiddenError("Confirm with your MFA code to approve.", code="MFA_STEP_UP_REQUIRED")
    return current_user


def require_role(role_name: str):
    """Dependency to check if user has specific role."""
    async def role_checker(
        roles: List[str] = Depends(get_user_roles),
    ) -> None:
        if "admin" in roles:
            return  # Admin has all roles
        if role_name not in roles:
            raise ForbiddenError(f"Role required: {role_name}")
    return role_checker


class RateLimiter:
    def __init__(self, requests: int = 100, window: int = 60):
        self.requests = requests
        self.window = window
        self._store: Dict[str, List[float]] = {}

    async def __call__(self, request: Request) -> None:
        if not settings.RATE_LIMIT_ENABLED:
            return
        client_ip = request.client.host if request.client else "unknown"
        key = f"{client_ip}:{request.url.path}"
        now = time.time()
        
        if key not in self._store:
            self._store[key] = []
        
        # Clean old entries
        self._store[key] = [ts for ts in self._store[key] if now - ts < self.window]
        
        if len(self._store[key]) >= self.requests:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Rate limit exceeded",
                headers={"Retry-After": str(self.window)}
            )
        
        self._store[key].append(now)