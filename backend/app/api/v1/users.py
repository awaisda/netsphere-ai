from typing import List, Optional
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.ext.asyncio import AsyncSession
from datetime import datetime, timezone
from sqlalchemy import select, func, update
from sqlalchemy.orm import selectinload
from app.api.deps import get_current_superuser, get_db, get_current_active_user
from app.core.exceptions import NotFoundError, ConflictError, ValidationError
from app.models import User, Role, UserRole, APIKey, Tenant, Session as SessionModel
from app.schemas import UserResponse, UserCreate, UserUpdate, RoleResponse, PaginatedResponse, APIKeyResponse, APIKeyCreate, APIKeyCreateResponse, RoleCreate, RoleUpdate, PasswordChangeRequest, TenantCreate
from app.core.security import generate_api_key, get_password_hash

router = APIRouter(prefix="/users", tags=["Users"])


@router.get("", response_model=PaginatedResponse[UserResponse])
async def list_users(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    sort: Optional[str] = Query(None),
    current_user: User = Depends(get_current_superuser),
    db: AsyncSession = Depends(get_db),
):
    """List all users (admin only)."""
    query = select(User)
    
    # Apply sorting
    sortable = {"created_at", "email", "username", "full_name", "last_login"}
    if sort and sort.lstrip("-") in sortable:
        column = getattr(User, sort.lstrip("-"))
        query = query.order_by(column.desc() if sort.startswith("-") else column)
    else:
        query = query.order_by(User.created_at.desc())
    
    # Count total
    count_query = select(func.count()).select_from(query.subquery())
    total = await db.scalar(count_query)
    
    # Apply pagination
    query = query.offset((page - 1) * page_size).limit(page_size)
    result = await db.execute(query)
    users = result.scalars().all()
    
    return PaginatedResponse(
        items=users,
        total=total,
        page=page,
        page_size=page_size,
        pages=(total + page_size - 1) // page_size,
    )


@router.post("", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
async def create_user(
    user_data: UserCreate,
    current_user: User = Depends(get_current_superuser),
    db: AsyncSession = Depends(get_db),
):
    """Create a new user (admin only)."""
    from app.core.security import validate_password_strength, get_password_hash
    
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
    if user_data.tenant_id and not await db.get(Tenant, user_data.tenant_id):
        raise ValidationError("Unknown tenant")
    user = User(
        email=user_data.email,
        username=user_data.username,
        password_hash=get_password_hash(user_data.password),
        full_name=user_data.full_name,
        tenant_id=user_data.tenant_id,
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


@router.post("/tenants", status_code=status.HTTP_201_CREATED)
async def create_tenant(
    data: TenantCreate,
    current_user: User = Depends(get_current_superuser),
    db: AsyncSession = Depends(get_db),
):
    """Create a customer tenant (platform staff only)."""
    if (await db.execute(select(Tenant).where(Tenant.name == data.name))).scalar_one_or_none():
        raise ConflictError("Tenant name already exists")
    tenant = Tenant(name=data.name)
    db.add(tenant)
    await db.commit()
    return {"id": str(tenant.id), "name": tenant.name}


@router.get("/tenants")
async def list_tenants(
    current_user: User = Depends(get_current_superuser),
    db: AsyncSession = Depends(get_db),
):
    tenants = (await db.execute(select(Tenant).order_by(Tenant.name))).scalars().all()
    return {"tenants": [{"id": str(t.id), "name": t.name} for t in tenants]}


# Role management
@router.get("/roles/", response_model=List[RoleResponse])
async def list_roles(
    current_user: User = Depends(get_current_superuser),
    db: AsyncSession = Depends(get_db),
):
    """List all roles."""
    result = await db.execute(select(Role).order_by(Role.name))
    return list(result.scalars().all())


@router.post("/roles/", response_model=RoleResponse, status_code=status.HTTP_201_CREATED)
async def create_role(
    role_data: RoleCreate,
    current_user: User = Depends(get_current_superuser),
    db: AsyncSession = Depends(get_db),
):
    """Create a new role."""
    name, description, permissions = role_data.name, role_data.description, role_data.permissions
    existing = await db.execute(select(Role).where(Role.name == name))
    if existing.scalar_one_or_none():
        raise ConflictError("Role already exists")
    
    role = Role(name=name, description=description, permissions=permissions or {})
    db.add(role)
    await db.commit()
    await db.refresh(role)
    return role


@router.patch("/roles/{role_id}", response_model=RoleResponse)
async def update_role(
    role_id: UUID,
    role_data: RoleUpdate,
    current_user: User = Depends(get_current_superuser),
    db: AsyncSession = Depends(get_db),
):
    """Update a role."""
    name, description, permissions = role_data.name, role_data.description, role_data.permissions
    role = await db.get(Role, role_id)
    if not role:
        raise NotFoundError("Role", str(role_id))
    
    if name is not None:
        existing = await db.execute(select(Role).where(Role.name == name, Role.id != role_id))
        if existing.scalar_one_or_none():
            raise ConflictError("Role name already in use")
        role.name = name
    
    if description is not None:
        role.description = description
    
    if permissions is not None:
        role.permissions = permissions
    
    await db.commit()
    await db.refresh(role)
    return role


@router.delete("/roles/{role_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_role(
    role_id: UUID,
    current_user: User = Depends(get_current_superuser),
    db: AsyncSession = Depends(get_db),
):
    """Delete a role."""
    role = await db.get(Role, role_id)
    if not role:
        raise NotFoundError("Role", str(role_id))
    
    if role.name in ["admin", "viewer"]:
        raise ValidationError("Cannot delete system roles")
    
    await db.delete(role)
    await db.commit()
    return


# Current user API keys (for /users/me/api-keys)
@router.get("/me/api-keys", response_model=List[APIKeyResponse])
async def list_my_api_keys(
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """List API keys for current user."""
    result = await db.execute(
        select(APIKey).where(APIKey.user_id == current_user.id).order_by(APIKey.created_at.desc())
    )
    return list(result.scalars().all())


@router.post("/me/api-keys", response_model=APIKeyCreateResponse, status_code=status.HTTP_201_CREATED)
async def create_my_api_key(
    key_data: APIKeyCreate,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Create a new API key for current user."""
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


@router.delete("/me/api-keys/{key_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_my_api_key(
    key_id: UUID,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Revoke an API key for current user."""
    api_key = await db.get(APIKey, key_id)
    if not api_key or api_key.user_id != current_user.id:
        raise NotFoundError("API Key", str(key_id))
    
    await db.delete(api_key)
    await db.commit()
    
    return


# Current user profile endpoints
@router.get("/me", response_model=UserResponse)
async def get_my_profile(current_user: User = Depends(get_current_active_user)):
    """Get current user profile."""
    return current_user


@router.patch("/me", response_model=UserResponse)
async def update_my_profile(
    user_update: UserUpdate,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Update current user profile."""
    if user_update.email is not None:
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


@router.post("/me/change-password")
async def change_my_password(
    body: PasswordChangeRequest,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Change current user password."""
    from app.core.security import verify_password
    
    if not verify_password(body.current_password, current_user.password_hash):
        raise HTTPException(status_code=400, detail="Current password is incorrect")
    
    from app.core.security import validate_password_strength
    errors = validate_password_strength(body.new_password)
    if errors:
        raise ValidationError("Password does not meet requirements", details={"errors": errors})
    
    current_user.password_hash = get_password_hash(body.new_password)
    # Sign out every refresh-token session; the client must log in again.
    await db.execute(
        update(SessionModel)
        .where(SessionModel.user_id == current_user.id, SessionModel.revoked_at.is_(None))
        .values(revoked_at=datetime.now(timezone.utc))
    )
    await db.commit()
    
    return {"message": "Password changed successfully"}


# Routes with a /{user_id} path parameter must come after the static /me and
# /roles routes, otherwise FastAPI matches "me" as a user_id.
@router.get("/{user_id}", response_model=UserResponse)
async def get_user(
    user_id: UUID,
    current_user: User = Depends(get_current_superuser),
    db: AsyncSession = Depends(get_db),
):
    """Get user by ID."""
    user = await db.get(User, user_id)
    if not user:
        raise NotFoundError("User", str(user_id))
    return user


@router.patch("/{user_id}", response_model=UserResponse)
async def update_user(
    user_id: UUID,
    user_update: UserUpdate,
    current_user: User = Depends(get_current_superuser),
    db: AsyncSession = Depends(get_db),
):
    """Update user (admin only)."""
    user = await db.get(User, user_id)
    if not user:
        raise NotFoundError("User", str(user_id))
    
    if user_update.email is not None:
        existing = await db.execute(
            select(User).where(User.email == user_update.email, User.id != user_id)
        )
        if existing.scalar_one_or_none():
            raise ConflictError("Email already in use")
        user.email = user_update.email
    
    if user_update.full_name is not None:
        user.full_name = user_update.full_name
    
    if user_update.is_active is not None:
        user.is_active = user_update.is_active
    
    await db.commit()
    await db.refresh(user)
    return user


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(
    user_id: UUID,
    current_user: User = Depends(get_current_superuser),
    db: AsyncSession = Depends(get_db),
):
    """Delete user (admin only)."""
    if user_id == current_user.id:
        raise ValidationError("Cannot delete your own account")
    
    user = await db.get(User, user_id)
    if not user:
        raise NotFoundError("User", str(user_id))
    
    await db.delete(user)
    await db.commit()
    return


@router.post("/{user_id}/roles", status_code=status.HTTP_200_OK)
async def assign_role(
    user_id: UUID,
    role_id: UUID,
    current_user: User = Depends(get_current_superuser),
    db: AsyncSession = Depends(get_db),
):
    """Assign role to user."""
    user = await db.get(User, user_id)
    if not user:
        raise NotFoundError("User", str(user_id))
    
    role = await db.get(Role, role_id)
    if not role:
        raise NotFoundError("Role", str(role_id))
    
    # Check if already assigned
    existing = await db.execute(
        select(UserRole).where(UserRole.user_id == user_id, UserRole.role_id == role_id)
    )
    if existing.scalar_one_or_none():
        raise ConflictError("Role already assigned to user")
    
    user_role = UserRole(user_id=user_id, role_id=role_id, assigned_by=current_user.id)
    db.add(user_role)
    await db.commit()
    
    return {"message": "Role assigned successfully"}


@router.delete("/{user_id}/roles/{role_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_role(
    user_id: UUID,
    role_id: UUID,
    current_user: User = Depends(get_current_superuser),
    db: AsyncSession = Depends(get_db),
):
    """Remove role from user."""
    user_role = await db.execute(
        select(UserRole).where(UserRole.user_id == user_id, UserRole.role_id == role_id)
    )
    user_role = user_role.scalar_one_or_none()
    if not user_role:
        raise NotFoundError("UserRole", f"{user_id}/{role_id}")
    
    await db.delete(user_role)
    await db.commit()
    return


@router.get("/{user_id}/api-keys", response_model=List[APIKeyResponse])
async def list_user_api_keys(
    user_id: UUID,
    current_user: User = Depends(get_current_superuser),
    db: AsyncSession = Depends(get_db),
):
    """List API keys for a user."""
    from app.models import APIKey
    result = await db.execute(
        select(APIKey).where(APIKey.user_id == user_id).order_by(APIKey.created_at.desc())
    )
    return list(result.scalars().all())
