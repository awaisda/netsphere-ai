from typing import List, Optional
from uuid import UUID
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from sqlalchemy.orm import selectinload
from app.api.deps import get_current_active_user, get_db, require_permission
from app.core.exceptions import NotFoundError, ValidationError
from app.core.websocket import broadcast_event
from app.services.cloud import CloudAdapterError, sync_provider
from app.models import CloudProvider, CloudResource
from app.schemas import (
    CloudProviderCreate, CloudProviderResponse, CloudProviderListResponse,
    CloudResourceResponse, CloudResourceListResponse,
)

router = APIRouter(prefix="/cloud", tags=["Cloud"])


@router.get("/providers", response_model=CloudProviderListResponse)
async def list_cloud_providers(
    current_user = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """List cloud providers."""
    result = await db.execute(select(CloudProvider).order_by(CloudProvider.created_at.desc()))
    return CloudProviderListResponse(providers=result.scalars().all())


@router.post("/providers", response_model=CloudProviderResponse, status_code=status.HTTP_201_CREATED)
async def create_cloud_provider(
    provider_data: CloudProviderCreate,
    current_user = Depends(require_permission("cloud", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Add cloud provider."""
    provider = CloudProvider(
        **provider_data.model_dump(),
        created_by=current_user.id,
    )
    db.add(provider)
    await db.commit()
    await db.refresh(provider)
    return provider


@router.get("/providers/{provider_id}", response_model=CloudProviderResponse)
async def get_cloud_provider(
    provider_id: UUID,
    current_user = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Get cloud provider."""
    provider = await db.get(CloudProvider, provider_id)
    if not provider:
        raise NotFoundError("Cloud Provider", str(provider_id))
    return provider


@router.patch("/providers/{provider_id}", response_model=CloudProviderResponse)
async def update_cloud_provider(
    provider_id: UUID,
    provider_data: CloudProviderCreate,
    current_user = Depends(require_permission("cloud", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Update cloud provider."""
    provider = await db.get(CloudProvider, provider_id)
    if not provider:
        raise NotFoundError("Cloud Provider", str(provider_id))
    
    for field, value in provider_data.model_dump().items():
        setattr(provider, field, value)
    
    await db.commit()
    await db.refresh(provider)
    return provider


@router.delete("/providers/{provider_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_cloud_provider(
    provider_id: UUID,
    current_user = Depends(require_permission("cloud", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Delete cloud provider."""
    provider = await db.get(CloudProvider, provider_id)
    if not provider:
        raise NotFoundError("Cloud Provider", str(provider_id))
    
    await db.delete(provider)
    await db.commit()
    return


@router.post("/providers/{provider_id}/sync")
async def sync_cloud_provider(
    provider_id: UUID,
    current_user = Depends(require_permission("cloud", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Sync resources from provider."""
    provider = await db.get(CloudProvider, provider_id)
    if not provider:
        raise NotFoundError("Cloud Provider", str(provider_id))
    
    if not provider.is_active:
        raise ValidationError("Cloud provider is disabled")
    try:
        summary = await sync_provider(db, provider)
    except CloudAdapterError as exc:
        raise ValidationError(f"Sync failed: {exc}")
    await db.commit()
    await broadcast_event("cloud.synced", summary)
    return {"message": "Sync completed", **summary}


@router.get("/providers/{provider_id}/resources", response_model=CloudResourceListResponse)
async def list_cloud_resources(
    provider_id: UUID,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    resource_type: Optional[str] = Query(None),
    current_user = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """List cloud resources."""
    provider = await db.get(CloudProvider, provider_id)
    if not provider:
        raise NotFoundError("Cloud Provider", str(provider_id))
    
    query = select(CloudResource).where(CloudResource.provider_id == provider_id)
    if resource_type:
        query = query.where(CloudResource.resource_type == resource_type)
    query = query.order_by(CloudResource.resource_type, CloudResource.name)
    
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    query = query.offset((page - 1) * page_size).limit(page_size)
    result = await db.execute(query)
    resources = result.scalars().all()
    
    return CloudResourceListResponse(resources=resources)