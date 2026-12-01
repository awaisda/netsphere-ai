from datetime import datetime, timezone
from typing import List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_active_user, get_db, require_permission
from app.core.exceptions import NotFoundError
from app.core.websocket import broadcast_event
from app.models import Alert, AlertStatusEnum, AlertRule, DeviceMetric, MetricDefinition, NetworkNode
from app.schemas import (
    AlertListResponse,
    AlertResponse,
    AlertRuleCreate,
    AlertRuleUpdate,
    AlertRuleListResponse,
    AlertRuleResponse,
    MetricDefinitionListResponse,
    MetricDefinitionResponse,
    MetricQueryRequest,
    MetricQueryResponse,
    NodeHealthResponse,
    PaginatedResponse,
)
from app.services.prometheus import node_health, query_metrics

router = APIRouter(prefix="/monitoring", tags=["Monitoring"])


async def _query_metrics_payload(request: MetricQueryRequest, db: AsyncSession) -> MetricQueryResponse:
    results = await query_metrics(
        db=db,
        metric_names=request.metric_names,
        start=request.start,
        end=request.end,
        step=request.step or "1m",
        node_ids=request.node_ids,
    )
    return MetricQueryResponse(results=results)


@router.post("/metrics", response_model=MetricQueryResponse)
async def query_metrics_post(
    request: MetricQueryRequest,
    current_user=Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Query time-series metrics from Prometheus with a stored-metrics fallback."""
    return await _query_metrics_payload(request, db)


@router.get("/metrics", response_model=MetricQueryResponse)
async def query_metrics_get(
    node_ids: Optional[List[UUID]] = Query(None),
    metric_names: Optional[List[str]] = Query(None),
    start: datetime = Query(...),
    end: datetime = Query(...),
    step: str = Query("1m"),
    current_user=Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """GET variant of the metrics query for simple integrations."""
    request = MetricQueryRequest(
        node_ids=node_ids,
        metric_names=metric_names,
        start=start,
        end=end,
        step=step,
    )
    return await _query_metrics_payload(request, db)


@router.get("/nodes/{node_id}/health", response_model=NodeHealthResponse)
async def get_node_health(
    node_id: UUID,
    current_user=Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Compute a node health score from the latest metrics and node status."""
    node = await db.get(NetworkNode, node_id)
    if node is None:
        raise NotFoundError("Node", str(node_id))
    return await node_health(db, node)


@router.get("/syslog")
async def list_syslog(
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    node_id: Optional[UUID] = Query(None),
    max_severity: Optional[int] = Query(None, ge=0, le=7, description="0=emergency .. 7=debug; 3 = errors and worse"),
    q: Optional[str] = Query(None, max_length=100),
    start: Optional[datetime] = Query(None),
    end: Optional[datetime] = Query(None),
    current_user=Depends(require_permission("monitoring", "read")),
    db: AsyncSession = Depends(get_db),
):
    """Search received syslog messages (device-supplied text: display it as plain text)."""
    from app.models import SyslogEvent

    query = select(SyslogEvent).order_by(SyslogEvent.received_at.desc(), SyslogEvent.id.desc())
    if node_id:
        query = query.where(SyslogEvent.node_id == node_id)
    if max_severity is not None:
        query = query.where(SyslogEvent.severity <= max_severity)
    if q:
        escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        query = query.where(SyslogEvent.message.ilike(f"%{escaped}%", escape="\\"))
    if start:
        query = query.where(SyslogEvent.received_at >= start)
    if end:
        query = query.where(SyslogEvent.received_at <= end)
    total = await db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = (await db.execute(query.offset((page - 1) * page_size).limit(page_size))).scalars().all()
    return {
        "items": [
            {"id": r.id, "received_at": r.received_at, "source_ip": str(r.source_ip), "node_id": r.node_id,
             "facility": r.facility, "severity": r.severity, "hostname": r.hostname, "app_name": r.app_name,
             "message": r.message}
            for r in rows
        ],
        "total": total, "page": page, "page_size": page_size,
    }


@router.get("/incidents")
async def list_incidents(
    window_minutes: int = Query(120, ge=5, le=1440),
    current_user=Depends(require_permission("monitoring", "read")),
    db: AsyncSession = Depends(get_db),
):
    """Open alerts grouped into incidents by topology adjacency, with a suggested root cause."""
    from app.services.correlation import open_incidents

    return {"incidents": await open_incidents(db, window_minutes)}


@router.get("/alerts", response_model=PaginatedResponse[AlertResponse])
async def list_alerts(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status_filter: Optional[List[str]] = Query(None, alias="status"),
    severity: Optional[List[str]] = Query(None),
    node_id: Optional[UUID] = Query(None),
    current_user=Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """List monitoring alerts."""
    query = select(Alert).order_by(Alert.starts_at.desc())
    if status_filter:
        query = query.where(Alert.status.in_(status_filter))
    if severity:
        query = query.where(Alert.severity.in_(severity))
    if node_id:
        query = query.where(Alert.node_id == node_id)

    total = await db.scalar(select(func.count()).select_from(query.subquery())) or 0
    result = await db.execute(query.offset((page - 1) * page_size).limit(page_size))
    alerts = [AlertResponse.model_validate(alert) for alert in result.scalars().all()]
    pages = (total + page_size - 1) // page_size if total else 0
    return PaginatedResponse(
        items=alerts, total=total, page=page, page_size=page_size, pages=pages
    )


@router.post("/alerts/{alert_id}/acknowledge", response_model=AlertResponse)
async def acknowledge_alert(
    alert_id: UUID,
    current_user=Depends(require_permission("monitoring", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Acknowledge a firing alert."""
    alert = await db.get(Alert, alert_id)
    if alert is None:
        raise NotFoundError("Alert", str(alert_id))
    if alert.status == AlertStatusEnum.FIRING:
        alert.status = AlertStatusEnum.ACKNOWLEDGED
        alert.acknowledged_at = datetime.now(timezone.utc)
        alert.acknowledged_by = current_user.id
        await db.flush()
        await broadcast_event(
            "alert.acknowledged",
            {"id": str(alert.id), "status": alert.status.value, "user_id": str(current_user.id)},
        )
    return AlertResponse.model_validate(alert)


@router.get("/rules", response_model=AlertRuleListResponse)
async def list_alert_rules(
    current_user=Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """List alert rules."""
    result = await db.execute(select(AlertRule).order_by(AlertRule.created_at.desc()))
    return AlertRuleListResponse(
        rules=[AlertRuleResponse.model_validate(rule) for rule in result.scalars().all()]
    )


@router.post("/rules", response_model=AlertRuleResponse, status_code=status.HTTP_201_CREATED)
async def create_alert_rule(
    rule_data: AlertRuleCreate,
    current_user=Depends(require_permission("monitoring", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Create a monitoring alert rule."""
    rule = AlertRule(**rule_data.model_dump(), created_by=current_user.id)
    db.add(rule)
    await db.flush()
    await db.refresh(rule)
    return AlertRuleResponse.model_validate(rule)


@router.patch("/rules/{rule_id}", response_model=AlertRuleResponse)
async def update_alert_rule(
    rule_id: UUID,
    rule_data: AlertRuleUpdate,
    current_user=Depends(require_permission("monitoring", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Update an alert rule."""
    rule = await db.get(AlertRule, rule_id)
    if rule is None:
        raise NotFoundError("Alert Rule", str(rule_id))
    for field, value in rule_data.model_dump(exclude_unset=True).items():
        setattr(rule, field, value)
    await db.flush()
    await db.refresh(rule)
    return AlertRuleResponse.model_validate(rule)


@router.delete("/rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_alert_rule(
    rule_id: UUID,
    current_user=Depends(require_permission("monitoring", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Delete an alert rule."""
    rule = await db.get(AlertRule, rule_id)
    if rule is None:
        raise NotFoundError("Alert Rule", str(rule_id))
    await db.delete(rule)


@router.get("/definitions", response_model=MetricDefinitionListResponse)
async def list_metric_definitions(
    current_user=Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """List metric definitions."""
    result = await db.execute(select(MetricDefinition).order_by(MetricDefinition.name))
    return MetricDefinitionListResponse(
        definitions=[
            MetricDefinitionResponse.model_validate(definition)
            for definition in result.scalars().all()
        ]
    )
