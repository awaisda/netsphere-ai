import secrets
from urllib.parse import urlencode
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Request, status, Response
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete, update, func
from app.api.deps import (
    get_current_user,
    get_current_active_user,
    get_current_superuser,
    get_db,
    get_user_permissions,
    get_user_roles,
    require_human_session,
)
from app.core.config import settings
from app.core.metrics import FAILED_LOGINS
from app.core.security import (
    verify_password,
    get_password_hash,
    validate_password_strength,
    create_token_pair,
    create_access_token,
    create_mfa_token,
    hash_token,
    create_refresh_token,
    decode_token,
    generate_api_key,
    verify_api_key,
    generate_mfa_secret,
    get_mfa_uri,
    get_mfa_qr_data_uri,
    verify_mfa_code,
    generate_backup_codes,
    hash_backup_code,
    verify_backup_code,
)
from app.core.exceptions import ValidationError, ConflictError, NotFoundError, ForbiddenError
from app.models import User, Session as SessionModel, APIKey, Role, UserRole
from app.schemas import (
    TokenResponse,
    RefreshTokenRequest,
    RefreshTokenResponse,
    UserCreate,
    UserUpdate,
    UserResponse,
    MFAEnableResponse,
    MFAVerifyRequest,
    MFALoginRequest,
    LogoutRequest,
    PermissionsResponse,
    APIKeyCreate,
    APIKeyResponse,
    APIKeyCreateResponse,
    RoleResponse,
)
import pyotp

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
async def register(user_data: UserCreate, db: AsyncSession = Depends(get_db)):
    """Register a new user (only when ALLOW_SELF_REGISTRATION is on; otherwise an admin creates accounts)."""
    if not settings.ALLOW_SELF_REGISTRATION:
        raise ForbiddenError("Self-registration is disabled; ask an administrator for an account", code="REGISTRATION_DISABLED")
    # Check if user exists
    existing = await db.execute(
        select(User).where((User.email == user_data.email) | (User.username == user_data.username))
    )
    if existing.scalar_one_or_none():
        raise ConflictError("Email or username already registered")

    # Validate password strength
    errors = validate_password_strength(user_data.password)
    if errors:
        raise ValidationError("Password does not meet requirements", details={"errors": errors})

    # Create user
    user = User(
        email=user_data.email,
        username=user_data.username,
        password_hash=get_password_hash(user_data.password),
        full_name=user_data.full_name,
    )
    db.add(user)
    await db.flush()

    # Assign default role (viewer)
    viewer_role = await db.execute(select(Role).where(Role.name == "viewer"))
    viewer_role = viewer_role.scalar_one_or_none()
    if viewer_role:
        user_role = UserRole(user_id=user.id, role_id=viewer_role.id)
        db.add(user_role)

    await db.commit()
    await db.refresh(user)
    return user


async def _issue_session(
    db: AsyncSession, user: User, request: Optional[Request], amr: Optional[List[str]] = None
) -> TokenResponse:
    """Create a token pair and persist the refresh-token session."""
    if request:
        request.state.user_id = user.id
    user.last_login = datetime.now(timezone.utc)
    roles_result = await db.execute(
        select(Role.name).join(UserRole).where(UserRole.user_id == user.id)
    )
    roles = list(roles_result.scalars().all())
    tokens = create_token_pair(user.id, roles=roles, amr=amr or ["pwd"])

    session = SessionModel(
        user_id=user.id,
        refresh_token_hash=hash_token(tokens.refresh_token),
        user_agent=(request.headers.get("user-agent") or "")[:500] if request else None,
        ip_address=request.client.host if request and request.client else None,
        expires_at=datetime.now(timezone.utc) + timedelta(days=settings.JWT_REFRESH_TOKEN_EXPIRE_DAYS),
    )
    db.add(session)
    await db.commit()
    return TokenResponse(
        access_token=tokens.access_token,
        refresh_token=tokens.refresh_token,
        expires_in=tokens.expires_in,
    )


@router.post("/login", response_model=TokenResponse)
async def login(
    request: Request,
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: AsyncSession = Depends(get_db),
):
    """Login with username/email and password.

    If the account has MFA enabled, no tokens are issued here: the response has
    `mfa_required=true` and an `mfa_token` to exchange at `/auth/mfa/login`.
    """
    result = await db.execute(
        select(User).where((User.username == form_data.username) | (User.email == form_data.username))
    )
    user = result.scalar_one_or_none()

    if user is not None and _locked(user):
        request.state.audit_detail = {"username": form_data.username[:100], "locked": True}
        raise _too_many()
    if not user or not verify_password(form_data.password, user.password_hash):
        FAILED_LOGINS.inc()
        request.state.audit_detail = {"username": form_data.username[:100]}
        if user is not None:
            await _register_failure(db, user)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is disabled",
        )

    if user.mfa_enabled:
        return TokenResponse(mfa_required=True, mfa_token=create_mfa_token(user.id))

    user.failed_login_count, user.locked_until = 0, None
    return await _issue_session(db, user, request)


def _locked(user: User) -> bool:
    return bool(user.locked_until and user.locked_until > datetime.now(timezone.utc))


async def _register_failure(db: AsyncSession, user: User) -> None:
    """Count a failed credential check; lock the account after MAX_FAILED_LOGINS. Commits (the caller is about to raise)."""
    user.failed_login_count = (user.failed_login_count or 0) + 1
    if user.failed_login_count >= settings.MAX_FAILED_LOGINS:
        user.locked_until = datetime.now(timezone.utc) + timedelta(minutes=settings.LOCKOUT_MINUTES)
        user.failed_login_count = 0
    await db.commit()


def _too_many() -> HTTPException:
    return HTTPException(
        status_code=429, detail="Too many failed attempts; try again later",
        headers={"Retry-After": str(settings.LOCKOUT_MINUTES * 60)},
    )


@router.get("/sso/config")
async def sso_config():
    return {"enabled": settings.OIDC_ENABLED}


@router.get("/sso/login")
async def sso_login():
    """Start single sign-on: redirect the browser to the identity provider."""
    from fastapi.responses import RedirectResponse

    from app.services.oidc import SsoError, login_url

    try:
        return RedirectResponse(await login_url(), status_code=302)
    except SsoError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/sso/callback")
async def sso_callback(request: Request, code: str, state: str, db: AsyncSession = Depends(get_db)):
    """The IdP redirects here. Tokens go back to the SPA in the URL *fragment* (never sent to servers or logged)."""
    from fastapi.responses import RedirectResponse

    from app.services.oidc import SsoError, verified_email

    try:
        email = await verified_email(code, state)
    except SsoError as exc:
        request.state.audit_detail = {"sso_error": str(exc)[:200]}
        raise HTTPException(status_code=401, detail=str(exc))
    user = (await db.execute(select(User).where(func.lower(User.email) == email))).scalar_one_or_none()
    if user is None and settings.OIDC_AUTO_PROVISION:
        local = email.split("@")[0][:40]
        user = User(email=email, username=f"{local}-{secrets.token_hex(3)}", password_hash=get_password_hash(secrets.token_urlsafe(32)))
        db.add(user)
        await db.flush()
        viewer = (await db.execute(select(Role).where(Role.name == "viewer"))).scalar_one_or_none()
        if viewer:
            db.add(UserRole(user_id=user.id, role_id=viewer.id))
    if user is None or not user.is_active:
        raise HTTPException(status_code=403, detail="No active NetSphere account for this identity")
    # An SSO session is not an MFA session: approvals still need an in-app step-up (amr has no "otp").
    tokens = await _issue_session(db, user, request, amr=["sso"])
    fragment = urlencode({"access_token": tokens.access_token, "refresh_token": tokens.refresh_token})
    return RedirectResponse(f"{settings.OIDC_FRONTEND_URL.rstrip('/')}/login#{fragment}", status_code=302)


def _consume_mfa_code(user: User, code: str) -> bool:
    """Accept a TOTP code, or a single-use backup code (which is then removed)."""
    if user.mfa_secret and code.isdigit() and verify_mfa_code(user.mfa_secret, code):
        return True
    remaining = list(user.mfa_backup_codes or [])
    for index, hashed_code in enumerate(remaining):
        if verify_backup_code(code, hashed_code):
            remaining.pop(index)
            # Reassign (not mutate in place) so SQLAlchemy detects the ARRAY change.
            user.mfa_backup_codes = remaining
            return True
    return False


@router.post("/mfa/login", response_model=TokenResponse)
async def mfa_login(
    body: MFALoginRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Second login step for MFA-enabled accounts."""
    try:
        payload = decode_token(body.mfa_token)
    except ValueError as exc:
        raise HTTPException(status_code=401, detail=str(exc))
    if payload.type != "mfa":
        raise HTTPException(status_code=401, detail="Invalid token type")

    user = await db.get(User, UUID(payload.sub))
    if not user or not user.is_active or not user.mfa_enabled:
        raise HTTPException(status_code=401, detail="Invalid MFA session")
    if _locked(user):
        raise _too_many()
    if not _consume_mfa_code(user, body.code):
        await _register_failure(db, user)  # a 6-digit code must not be brute-forceable
        raise HTTPException(status_code=401, detail="Invalid MFA code")

    user.failed_login_count, user.locked_until = 0, None
    return await _issue_session(db, user, request, amr=["pwd", "otp"])


@router.post("/mfa/step-up", response_model=RefreshTokenResponse)
async def mfa_step_up(
    body: MFAVerifyRequest,
    current_user: User = Depends(require_human_session),
    db: AsyncSession = Depends(get_db),
):
    """Re-confirm MFA in an existing session; returns an access token valid for approvals."""
    if not current_user.mfa_enabled:
        raise HTTPException(status_code=400, detail="MFA is not enabled for this account")
    if not _consume_mfa_code(current_user, body.code):
        raise HTTPException(status_code=401, detail="Invalid MFA code")
    roles_result = await db.execute(
        select(Role.name).join(UserRole).where(UserRole.user_id == current_user.id)
    )
    access_token = create_access_token(
        current_user.id, roles=list(roles_result.scalars().all()), amr=["pwd", "otp"]
    )
    await db.commit()
    return RefreshTokenResponse(
        access_token=access_token,
        expires_in=settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )


@router.post("/refresh", response_model=RefreshTokenResponse)
async def refresh_token(
    request: RefreshTokenRequest,
    db: AsyncSession = Depends(get_db),
):
    """Refresh access token using refresh token."""
    try:
        payload = decode_token(request.refresh_token)
    except ValueError as e:
        raise HTTPException(status_code=401, detail=str(e))
    if payload.type != "refresh":
        raise HTTPException(status_code=401, detail="Invalid token type")

    # Look the session up by the token's own hash: a user can have many sessions.
    session_result = await db.execute(
        select(SessionModel).where(
            SessionModel.user_id == UUID(payload.sub),
            SessionModel.refresh_token_hash == hash_token(request.refresh_token),
            SessionModel.revoked_at.is_(None),
            SessionModel.expires_at > datetime.now(timezone.utc),
        )
    )
    session = session_result.scalar_one_or_none()
    if not session:
        # A refresh token that was already used/revoked is being replayed: assume theft, end every session.
        replayed = await db.scalar(select(SessionModel.id).where(
            SessionModel.user_id == UUID(payload.sub), SessionModel.refresh_token_hash == hash_token(request.refresh_token),
            SessionModel.revoked_at.isnot(None),
        ))
        if replayed:
            await db.execute(update(SessionModel).where(SessionModel.user_id == UUID(payload.sub), SessionModel.revoked_at.is_(None))
                             .values(revoked_at=datetime.now(timezone.utc)))
            await db.commit()
        raise HTTPException(status_code=401, detail="Invalid or revoked refresh token")

    user = await db.get(User, session.user_id)
    if not user or not user.is_active:
        raise HTTPException(status_code=401, detail="User account is disabled")

    roles_result = await db.execute(
        select(Role.name).join(UserRole).where(UserRole.user_id == user.id)
    )
    roles = list(roles_result.scalars().all())

    # Rotation: every refresh token works once; the replacement starts a new session row.
    tokens = create_token_pair(user.id, roles=roles, amr=["pwd"])
    session.revoked_at = datetime.now(timezone.utc)
    db.add(SessionModel(
        user_id=user.id, refresh_token_hash=hash_token(tokens.refresh_token), user_agent=session.user_agent,
        ip_address=session.ip_address, expires_at=session.expires_at,
    ))
    await db.commit()

    return RefreshTokenResponse(
        access_token=tokens.access_token,
        refresh_token=tokens.refresh_token,
        expires_in=settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )


@router.post("/logout")
async def logout(
    body: Optional[LogoutRequest] = None,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Revoke the session for the given refresh token, or all of the user's sessions."""
    query = update(SessionModel).where(
        SessionModel.user_id == current_user.id,
        SessionModel.revoked_at.is_(None),
    )
    if body and body.refresh_token:
        query = query.where(SessionModel.refresh_token_hash == hash_token(body.refresh_token))
    await db.execute(query.values(revoked_at=datetime.now(timezone.utc)))
    await db.commit()
    return {"message": "Logged out successfully"}


@router.get("/me/permissions", response_model=PermissionsResponse)
async def get_my_permissions(
    current_user: User = Depends(get_current_active_user),
    roles: List[str] = Depends(get_user_roles),
    permissions: Dict[str, List[str]] = Depends(get_user_permissions),
):
    """Roles and merged permissions of the current user (used by the UI for gating)."""
    if current_user.is_superuser:
        permissions = {**permissions, "*": ["*"]}
    return PermissionsResponse(roles=roles, permissions=permissions, is_superuser=current_user.is_superuser)


@router.get("/me", response_model=UserResponse)
async def get_current_user_profile(current_user: User = Depends(get_current_active_user)):
    """Get current user profile."""
    return current_user


@router.patch("/me", response_model=UserResponse)
async def update_current_user(
    user_update: UserUpdate,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Update current user profile."""
    if user_update.email is not None:
        # Check if email is taken
        existing = await db.execute(
            select(User).where(User.email == user_update.email, User.id != current_user.id)
        )
        if existing.scalar_one_or_none():
            raise ConflictError("Email already in use")
        current_user.email = user_update.email

    if user_update.full_name is not None:
        current_user.full_name = user_update.full_name

    await db.commit()
    await db.refresh(current_user)
    return current_user


@router.post("/mfa/enable", response_model=MFAEnableResponse)
async def enable_mfa(current_user: User = Depends(get_current_active_user), db: AsyncSession = Depends(get_db)):
    """Enable MFA for current user."""
    if current_user.mfa_enabled:
        raise ConflictError("MFA is already enabled")

    secret = generate_mfa_secret()
    qr_code = get_mfa_uri(current_user.email, secret)
    backup_codes = generate_backup_codes()

    # Store secret and hashed backup codes temporarily
    current_user.mfa_secret = secret
    current_user.mfa_backup_codes = [hash_backup_code(code) for code in backup_codes]

    await db.commit()

    return MFAEnableResponse(
        secret=secret,
        qr_code=qr_code,
        qr_code_image=get_mfa_qr_data_uri(qr_code),
        backup_codes=backup_codes,
    )


@router.post("/mfa/verify")
async def verify_mfa(
    request: MFAVerifyRequest,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Verify MFA code and enable MFA."""
    if not current_user.mfa_secret:
        raise HTTPException(status_code=400, detail="MFA not initialized")

    if current_user.mfa_enabled:
        raise ConflictError("MFA is already enabled")

    # Enabling MFA requires a real TOTP code, proving the authenticator is set up.
    if not request.code.isdigit() or not verify_mfa_code(current_user.mfa_secret, request.code):
        raise HTTPException(status_code=400, detail="Invalid MFA code")

    current_user.mfa_enabled = True
    await db.commit()

    return {"message": "MFA enabled successfully"}


@router.post("/mfa/disable")
async def disable_mfa(
    request: MFAVerifyRequest,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Disable MFA for current user (requires a current TOTP or backup code)."""
    if not current_user.mfa_enabled:
        raise ConflictError("MFA is not enabled")
    if not _consume_mfa_code(current_user, request.code):
        raise HTTPException(status_code=400, detail="Invalid MFA code")

    current_user.mfa_enabled = False
    current_user.mfa_secret = None
    current_user.mfa_backup_codes = None

    await db.commit()

    return {"message": "MFA disabled successfully"}


@router.get("/sessions")
async def list_sessions(current_user: User = Depends(get_current_active_user), db: AsyncSession = Depends(get_db)):
    """List active sessions for current user."""
    result = await db.execute(
        select(SessionModel).where(
            SessionModel.user_id == current_user.id,
            SessionModel.revoked_at.is_(None),
            SessionModel.expires_at > datetime.now(timezone.utc),
        ).order_by(SessionModel.created_at.desc())
    )
    sessions = result.scalars().all()

    return {
        "sessions": [
            {
                "id": s.id,
                "user_agent": s.user_agent,
                "ip_address": str(s.ip_address) if s.ip_address else None,
                "created_at": s.created_at,
                "expires_at": s.expires_at,
            }
            for s in sessions
        ]
    }


@router.delete("/sessions/{session_id}")
async def revoke_session(
    session_id: UUID,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Revoke a specific session."""
    session = await db.get(SessionModel, session_id)
    if not session or session.user_id != current_user.id:
        raise NotFoundError("Session", str(session_id))

    session.revoked_at = datetime.now(timezone.utc)
    await db.commit()

    return Response(status_code=status.HTTP_204_NO_CONTENT)


# API Key Management
@router.get("/api-keys", response_model=List[APIKeyResponse])
async def list_api_keys(current_user: User = Depends(get_current_active_user), db: AsyncSession = Depends(get_db)):
    """List API keys for current user."""
    result = await db.execute(
        select(APIKey).where(APIKey.user_id == current_user.id).order_by(APIKey.created_at.desc())
    )
    return list(result.scalars().all())


@router.post("/api-keys", response_model=APIKeyCreateResponse, status_code=status.HTTP_201_CREATED)
async def create_api_key(
    key_data: APIKeyCreate,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Create a new API key."""
    key, key_hash, key_prefix = generate_api_key()

    api_key = APIKey(
        name=key_data.name,
        key_hash=key_hash,
        key_prefix=key_prefix,
        user_id=current_user.id,
        scopes=key_data.scopes,
        expires_at=key_data.expires_at,
    )
    db.add(api_key)
    await db.commit()
    await db.refresh(api_key)

    return APIKeyCreateResponse(**api_key.__dict__, key=key)


@router.delete("/api-keys/{key_id}")
async def revoke_api_key(
    key_id: UUID,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Revoke an API key."""
    api_key = await db.get(APIKey, key_id)
    if not api_key or api_key.user_id != current_user.id:
        raise NotFoundError("API Key", str(key_id))

    await db.delete(api_key)
    await db.commit()

    return Response(status_code=status.HTTP_204_NO_CONTENT)