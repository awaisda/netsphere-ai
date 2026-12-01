from datetime import datetime, timezone
from typing import List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_active_user, get_db, require_permission
from app.core.exceptions import NotFoundError
from app.core.websocket import broadcast_event
from app.models import DetectionRule, SecurityAlert, SecurityEvent
from app.schemas import (
    DetectionRuleCreate,
    DetectionRuleUpdate,
    DetectionRuleListResponse,
    DetectionRuleResponse,
    PaginatedResponse,
    SecurityAlertResponse,
    SecurityAlertUpdate,
    SecurityEventResponse,
)

router = APIRouter(prefix="/security", tags=["Security"])


@router.get("/events", response_model=PaginatedResponse[SecurityEventResponse])
async def list_security_events(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    event_type: Optional[str] = Query(None),
    severity: Optional[List[str]] = Query(None),
    source_ip: Optional[str] = Query(None),
    start: Optional[datetime] = Query(None),
    end: Optional[datetime] = Query(None),
    current_user=Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """List security events."""
    query = select(SecurityEvent).order_by(SecurityEvent.detected_at.desc())
    if event_type:
        query = query.where(SecurityEvent.event_type == event_type)
    if severity:
        query = query.where(SecurityEvent.severity.in_(severity))
    if source_ip:
        query = query.where(SecurityEvent.source_ip == source_ip)
    if start:
        query = query.where(SecurityEvent.detected_at >= start)
    if end:
        query = query.where(SecurityEvent.detected_at <= end)

    total = await db.scalar(select(func.count()).select_from(query.subquery())) or 0
    result = await db.execute(query.offset((page - 1) * page_size).limit(page_size))
    items = [SecurityEventResponse.model_validate(event) for event in result.scalars().all()]
    pages = (total + page_size - 1) // page_size if total else 0
    return PaginatedResponse(
        items=items, total=total, page=page, page_size=page_size, pages=pages
    )


@router.get("/alerts", response_model=PaginatedResponse[SecurityAlertResponse])
async def list_security_alerts(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status_filter: Optional[List[str]] = Query(None, alias="status"),
    severity: Optional[List[str]] = Query(None),
    current_user=Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """List security alerts."""
    query = select(SecurityAlert).order_by(SecurityAlert.created_at.desc())
    if status_filter:
        query = query.where(SecurityAlert.status.in_(status_filter))
    if severity:
        query = query.where(SecurityAlert.severity.in_(severity))

    total = await db.scalar(select(func.count()).select_from(query.subquery())) or 0
    result = await db.execute(query.offset((page - 1) * page_size).limit(page_size))
    items = [SecurityAlertResponse.model_validate(alert) for alert in result.scalars().all()]
    pages = (total + page_size - 1) // page_size if total else 0
    return PaginatedResponse(
        items=items, total=total, page=page, page_size=page_size, pages=pages
    )


@router.get("/alerts/{alert_id}", response_model=SecurityAlertResponse)
async def get_security_alert(
    alert_id: UUID,
    current_user=Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Get a security alert."""
    alert = await db.get(SecurityAlert, alert_id)
    if alert is None:
        raise NotFoundError("Security Alert", str(alert_id))
    return alert


@router.patch("/alerts/{alert_id}", response_model=SecurityAlertResponse)
async def update_security_alert(
    alert_id: UUID,
    update_data: SecurityAlertUpdate,
    current_user=Depends(require_permission("security", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Update a security alert (status/assignee)."""
    alert = await db.get(SecurityAlert, alert_id)
    if alert is None:
        raise NotFoundError("Security Alert", str(alert_id))

    payload = update_data.model_dump(exclude_unset=True)
    for field, value in payload.items():
        setattr(alert, field, value)
    if payload.get("status") in {"resolved", "false_positive"}:
        alert.resolved_at = datetime.now(timezone.utc)
        alert.resolved_by = current_user.id
    await db.flush()
    await db.refresh(alert)
    await broadcast_event(
        "security.alert.updated",
        {
            "id": str(alert.id),
            "status": alert.status.value if hasattr(alert.status, "value") else alert.status,
        },
    )
    return alert


@router.get("/rules", response_model=DetectionRuleListResponse)
async def list_detection_rules(
    current_user=Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """List detection rules."""
    result = await db.execute(select(DetectionRule).order_by(DetectionRule.created_at.desc()))
    return DetectionRuleListResponse(
        rules=[
            DetectionRuleResponse.model_validate(rule)
            for rule in result.scalars().all()
        ]
    )


@router.post("/rules", response_model=DetectionRuleResponse, status_code=status.HTTP_201_CREATED)
async def create_detection_rule(
    rule_data: DetectionRuleCreate,
    current_user=Depends(require_permission("security", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Create a detection rule."""
    rule = DetectionRule(**rule_data.model_dump(), created_by=current_user.id)
    db.add(rule)
    await db.flush()
    await db.refresh(rule)
    return DetectionRuleResponse.model_validate(rule)


@router.patch("/rules/{rule_id}", response_model=DetectionRuleResponse)
async def update_detection_rule(
    rule_id: UUID,
    rule_data: DetectionRuleUpdate,
    current_user=Depends(require_permission("security", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Update a detection rule."""
    rule = await db.get(DetectionRule, rule_id)
    if rule is None:
        raise NotFoundError("Detection Rule", str(rule_id))
    for field, value in rule_data.model_dump(exclude_unset=True).items():
        setattr(rule, field, value)
    await db.flush()
    await db.refresh(rule)
    return DetectionRuleResponse.model_validate(rule)


@router.delete("/rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_detection_rule(
    rule_id: UUID,
    current_user=Depends(require_permission("security", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Delete a detection rule."""
    rule = await db.get(DetectionRule, rule_id)
    if rule is None:
        raise NotFoundError("Detection Rule", str(rule_id))
    await db.delete(rule)
