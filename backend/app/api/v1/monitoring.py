from datetime import datetime, timezone
from typing import List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_active_user, get_db, require_permission
from app.core.exceptions import NotFoundError, ValidationError
from app.core.websocket import broadcast_event
from app.models import Alert, AlertStatusEnum, AlertRule, DeviceMetric, MetricDefinition, NetworkNode
from app.schemas import (
    ChannelCreate, ChannelUpdate, MaintenanceCreate, LogRuleCreate, LogRuleUpdate,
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


def _channel_json(channel) -> dict:
    return {"id": str(channel.id), "name": channel.name, "kind": channel.kind, "host": channel.host,
            "min_severity": channel.min_severity, "is_enabled": channel.is_enabled}  # never the URL


async def _checked_host(url: str) -> str:
    from urllib.parse import urlparse

    from app.services.alerting import UnsafeUrl, assert_safe_url

    try:
        await assert_safe_url(url)
    except UnsafeUrl as exc:
        raise ValidationError(str(exc))
    return urlparse(url).hostname or ""


@router.get("/channels")
async def list_channels(current_user=Depends(require_permission("monitoring", "write")), db: AsyncSession = Depends(get_db)):
    from app.models import NotificationChannel

    rows = (await db.execute(select(NotificationChannel).order_by(NotificationChannel.name))).scalars().all()
    return {"channels": [_channel_json(c) for c in rows]}


@router.post("/channels", status_code=status.HTTP_201_CREATED)
async def create_channel(data: ChannelCreate, current_user=Depends(require_permission("monitoring", "write")), db: AsyncSession = Depends(get_db)):
    """Add a webhook/Slack destination for new alerts. The URL is encrypted and never shown again."""
    from app.core.crypto import encrypt
    from app.core.exceptions import ConflictError
    from app.models import NotificationChannel

    if (await db.execute(select(NotificationChannel).where(NotificationChannel.name == data.name))).scalar_one_or_none():
        raise ConflictError("A channel with this name already exists")
    channel = NotificationChannel(name=data.name, kind=data.kind, url_encrypted=encrypt(data.url), host=await _checked_host(data.url), min_severity=data.min_severity)
    db.add(channel)
    await db.commit()
    return _channel_json(channel)


@router.patch("/channels/{channel_id}")
async def update_channel(channel_id: UUID, data: ChannelUpdate, current_user=Depends(require_permission("monitoring", "write")), db: AsyncSession = Depends(get_db)):
    from app.core.crypto import encrypt
    from app.models import NotificationChannel

    channel = await db.get(NotificationChannel, channel_id)
    if channel is None:
        raise NotFoundError("Channel", str(channel_id))
    if data.url is not None:
        channel.host, channel.url_encrypted = await _checked_host(data.url), encrypt(data.url)
    if data.min_severity is not None:
        channel.min_severity = data.min_severity
    if data.is_enabled is not None:
        channel.is_enabled = data.is_enabled
    await db.commit()
    return _channel_json(channel)


@router.delete("/channels/{channel_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_channel(channel_id: UUID, current_user=Depends(require_permission("monitoring", "write")), db: AsyncSession = Depends(get_db)):
    from app.models import NotificationChannel

    channel = await db.get(NotificationChannel, channel_id)
    if channel is None:
        raise NotFoundError("Channel", str(channel_id))
    await db.delete(channel)
    await db.commit()


@router.post("/channels/{channel_id}/test")
async def test_channel(channel_id: UUID, current_user=Depends(require_permission("monitoring", "write")), db: AsyncSession = Depends(get_db)):
    """Send a clearly labelled test message so the owner can confirm the destination works."""
    import httpx

    from app.models import NotificationChannel
    from app.services.alerting import _deliver

    channel = await db.get(NotificationChannel, channel_id)
    if channel is None:
        raise NotFoundError("Channel", str(channel_id))
    body = {"text": ":white_check_mark: NetSphere AI test notification"} if channel.kind == "slack" else {"source": "netsphere", "event": "test"}
    error = await _deliver(channel, body, httpx.AsyncClient)
    return {"ok": error is None, "error": error}


@router.get("/notifications/log")
async def notification_log(limit: int = Query(50, ge=1, le=200), current_user=Depends(require_permission("monitoring", "write")), db: AsyncSession = Depends(get_db)):
    from app.models import NotificationLog

    rows = (await db.execute(select(NotificationLog).order_by(NotificationLog.id.desc()).limit(limit))).scalars().all()
    return {"items": [{"id": r.id, "channel_id": str(r.channel_id), "alert_id": str(r.alert_id) if r.alert_id else None,
                       "status": r.status, "error": r.error, "created_at": r.created_at} for r in rows]}


@router.get("/maintenance")
async def list_maintenance(current_user=Depends(require_permission("monitoring", "read")), db: AsyncSession = Depends(get_db)):
    from app.models import MaintenanceWindow

    rows = (await db.execute(select(MaintenanceWindow).order_by(MaintenanceWindow.starts_at.desc()).limit(200))).scalars().all()
    return {"windows": [{"id": str(w.id), "name": w.name, "node_id": str(w.node_id) if w.node_id else None,
                         "starts_at": w.starts_at, "ends_at": w.ends_at} for w in rows]}


@router.post("/maintenance", status_code=status.HTTP_201_CREATED)
async def create_maintenance(data: MaintenanceCreate, current_user=Depends(require_permission("monitoring", "write")), db: AsyncSession = Depends(get_db)):
    """Suppress alerts for one node (or everything) during planned work."""
    from app.models import MaintenanceWindow

    if data.node_id and not await db.get(NetworkNode, data.node_id):
        raise NotFoundError("Node", str(data.node_id))
    window = MaintenanceWindow(name=data.name, node_id=data.node_id, starts_at=data.starts_at, ends_at=data.ends_at, created_by=current_user.id)
    db.add(window)
    await db.commit()
    return {"id": str(window.id), "name": window.name, "node_id": str(window.node_id) if window.node_id else None}


@router.delete("/maintenance/{window_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_maintenance(window_id: UUID, current_user=Depends(require_permission("monitoring", "write")), db: AsyncSession = Depends(get_db)):
    from app.models import MaintenanceWindow

    window = await db.get(MaintenanceWindow, window_id)
    if window is None:
        raise NotFoundError("Maintenance window", str(window_id))
    await db.delete(window)
    await db.commit()


@router.get("/report")
async def service_report(
    days: int = Query(7, ge=1, le=90),
    format: str = Query("json", pattern="^(json|html)$"),
    current_user=Depends(require_permission("monitoring", "read")),
    db: AsyncSession = Depends(get_db),
):
    """Availability, busiest devices, alert statistics and changes for the period (tenant users: their own devices)."""
    from fastapi.responses import HTMLResponse

    from app.services.report import build_report, render_html

    report = await build_report(db, days)
    return HTMLResponse(render_html(report)) if format == "html" else report


def _log_rule_json(rule) -> dict:
    return {"id": str(rule.id), "name": rule.name, "pattern": rule.pattern, "max_severity": rule.max_severity, "min_count": rule.min_count,
            "window_seconds": rule.window_seconds, "alert_severity": rule.alert_severity, "is_enabled": rule.is_enabled}


@router.get("/log-rules")
async def list_log_rules(current_user=Depends(require_permission("monitoring", "read")), db: AsyncSession = Depends(get_db)):
    from app.models import LogRule

    return {"rules": [_log_rule_json(r) for r in (await db.execute(select(LogRule).order_by(LogRule.name))).scalars()]}


@router.post("/log-rules", status_code=status.HTTP_201_CREATED)
async def create_log_rule(data: LogRuleCreate, current_user=Depends(require_permission("monitoring", "write")), db: AsyncSession = Depends(get_db)):
    """Alert when syslog messages matching a pattern arrive (e.g. 'bgp*down', 'authentication failed' x5 in 5 min)."""
    from app.core.exceptions import ConflictError
    from app.models import LogRule

    if (await db.execute(select(LogRule).where(LogRule.name == data.name))).scalar_one_or_none():
        raise ConflictError("A log rule with this name already exists")
    rule = LogRule(**data.model_dump())
    db.add(rule)
    await db.commit()
    return _log_rule_json(rule)


@router.patch("/log-rules/{rule_id}")
async def update_log_rule(rule_id: UUID, data: LogRuleUpdate, current_user=Depends(require_permission("monitoring", "write")), db: AsyncSession = Depends(get_db)):
    from app.models import LogRule

    rule = await db.get(LogRule, rule_id)
    if rule is None:
        raise NotFoundError("Log rule", str(rule_id))
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(rule, field, value)
    await db.commit()
    return _log_rule_json(rule)


@router.delete("/log-rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_log_rule(rule_id: UUID, current_user=Depends(require_permission("monitoring", "write")), db: AsyncSession = Depends(get_db)):
    from app.models import LogRule

    rule = await db.get(LogRule, rule_id)
    if rule is None:
        raise NotFoundError("Log rule", str(rule_id))
    await db.delete(rule)
    await db.commit()


@router.get("/onboarding")
async def onboarding(current_user=Depends(require_permission("monitoring", "read")), db: AsyncSession = Depends(get_db)):
    """First-run checklist computed from real data (tenant users: about their own devices)."""
    from datetime import timedelta

    from app.models import ConfigSnapshot, LogRule, NotificationChannel, SyslogEvent

    async def count(model, *where) -> int:
        return await db.scalar(select(func.count()).select_from(model).where(*where)) or 0

    now = datetime.now(timezone.utc)
    steps = [
        ("devices", "Add your devices", await count(NetworkNode) > 0, "Use Discover on the Topology page to sweep a subnet, or add a device by hand.", "/topology"),
        ("snmp", "Give devices SNMP access", await count(NetworkNode, NetworkNode.snmp_config_encrypted.isnot(None)) > 0, "Open a device and set its SNMP credentials (v3 is best).", "/topology"),
        ("data", "See live metrics arrive", await count(DeviceMetric, DeviceMetric.recorded_at >= now - timedelta(minutes=15)) > 0, "Needs a Celery worker + beat running; press Poll now on a device to test.", "/monitoring"),
        ("rules", "Create an alert rule", await count(AlertRule) > 0, "For example: CPU above 85% for 5 minutes.", "/monitoring"),
        ("channel", "Send alerts to Slack or a webhook", await count(NotificationChannel) > 0, "Monitoring > Alerting: add a channel and press Send test.", "/monitoring"),
        ("syslog", "Receive syslog from devices", await count(SyslogEvent) > 0, "Set SYSLOG_ENABLED=true and point devices at UDP 514 (compose maps it to 5514).", "/monitoring"),
        ("logrules", "Alert on important log lines", await count(LogRule) > 0, "Monitoring > Syslog: add a rule such as 'bgp*down'.", "/monitoring"),
        ("backup", "Back up device configurations", await count(ConfigSnapshot) > 0, "Open a device, save its SSH login and press Back up now.", "/topology"),
        ("mfa", "Protect your account with MFA", bool(current_user.mfa_enabled), "Settings > Security: enable multi-factor authentication.", "/settings"),
    ]
    items = [{"id": i, "title": t, "done": d, "hint": h, "link": l} for i, t, d, h, l in steps]
    return {"steps": items, "done": sum(1 for s in items if s["done"]), "total": len(items)}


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
