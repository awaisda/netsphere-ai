"""
Monitoring tasks for alert evaluation and metric processing.
"""
import logging
from typing import Optional
from datetime import datetime, timezone, timedelta
from uuid import UUID
from celery import shared_task
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from app.core.database import db_manager
from app.tasks.runner import run_async
from app.models import AlertRule, Alert, AlertStatusEnum, AlertSeverityEnum, DeviceMetric, MetricDefinition, NetworkNode

logger = logging.getLogger(__name__)


@shared_task
def evaluate_alert_rules():
    """Evaluate all enabled alert rules against current metrics."""
    run_async(_evaluate_alert_rules_async())


async def _evaluate_alert_rules_async():
    """Async implementation of alert rule evaluation."""
    async with db_manager.session() as db:
        # Get all enabled alert rules
        rules = await db.execute(
            select(AlertRule).where(AlertRule.is_enabled == True)
        )
        rules = rules.scalars().all()
        
        for rule in rules:
            try:
                await _evaluate_rule(db, rule)
            except Exception as e:
                logger.exception(f"Error evaluating rule {rule.name}: {e}")
        
        await db.commit()
        from app.services.alerting import flush_new_alerts

        await flush_new_alerts(db)


async def _evaluate_rule(db: AsyncSession, rule: AlertRule):
    """Evaluate a single alert rule."""
    # Get recent metric values for the rule's metric
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=rule.duration_seconds)
    
    # Query metrics from DeviceMetric table
    metrics = await db.execute(
        select(DeviceMetric)
        .join(MetricDefinition, DeviceMetric.metric_definition_id == MetricDefinition.id)
        .where(
            MetricDefinition.name == rule.metric_name,
            DeviceMetric.recorded_at >= cutoff
        )
        .order_by(DeviceMetric.recorded_at.desc())
    )
    metrics = metrics.scalars().all()
    
    if not metrics:
        return
    
    # Latest sample per series = (node, labels such as interface or BGP peer); only that decides firing.
    latest = {}
    for metric in metrics:
        latest.setdefault((metric.node_id, _series_key(metric.labels)), metric)
    firing = set()
    for (node_id, key), metric in latest.items():
        value = float(metric.value) if metric.value is not None else 0
        if _check_condition(value, rule.condition, rule.threshold):
            firing.add((node_id, key))
            await _create_or_update_alert(db, rule, node_id, value, dict(key))

    # Resolve alerts for nodes that are no longer firing
    active_alerts = await db.execute(
        select(Alert).where(
            Alert.rule_id == rule.id,
            Alert.status == AlertStatusEnum.FIRING
        )
    )
    
    for alert in active_alerts.scalars().all():
        own = {k: v for k, v in (alert.labels or {}).items() if k not in (rule.labels or {})}
        if (alert.node_id, _series_key(own)) not in firing:
            alert.status = AlertStatusEnum.RESOLVED
            alert.resolved_at = datetime.now(timezone.utc)


def _series_key(labels) -> tuple:
    return tuple(sorted((str(k), str(v)) for k, v in (labels or {}).items()))


def _check_condition(value: float, condition: str, threshold: float) -> bool:
    """Check if value meets the alert condition."""
    if condition == "gt":
        return value > threshold
    elif condition == "lt":
        return value < threshold
    elif condition == "gte":
        return value >= threshold
    elif condition == "lte":
        return value <= threshold
    elif condition == "eq":
        return value == threshold
    elif condition == "neq":
        return value != threshold
    return False


async def _create_or_update_alert(db: AsyncSession, rule: AlertRule, node_id: UUID, current_value: float, series: Optional[dict] = None):
    """Create new alert or update existing one."""
    series = series or {}
    alert_labels = {**(rule.labels or {}), **series}
    # Check for existing firing alert for this exact series
    existing = await db.execute(
        select(Alert).where(
            Alert.rule_id == rule.id,
            Alert.node_id == node_id,
            Alert.status == AlertStatusEnum.FIRING,
            Alert.labels == alert_labels,
        )
    )
    existing = existing.scalar_one_or_none()
    
    if existing:
        # Update existing alert
        existing.current_value = current_value
        existing.threshold = rule.threshold
    else:
        # Create new alert
        node = await db.get(NetworkNode, node_id)
        from app.services.alerting import raise_alert

        alert = Alert(
            rule_id=rule.id,
            node_id=node_id,
            metric_name=rule.metric_name,
            current_value=current_value,
            threshold=rule.threshold,
            severity=rule.severity,
            status=AlertStatusEnum.FIRING,
            labels=alert_labels,
            annotations={**rule.annotations, "rule_name": rule.name, "node_name": node.name if node else "Unknown",
                         **({"series": ", ".join(f"{k}={v}" for k, v in series.items())} if series else {})},
            starts_at=datetime.now(timezone.utc),
        )
        await raise_alert(db, alert)


@shared_task
def resolve_log_alerts():
    """Close syslog-pattern alerts whose pattern went quiet (beat: every 5 minutes)."""
    return run_async(_resolve_log_alerts_async())


async def _resolve_log_alerts_async():
    from app.services.logrules import resolve_quiet_alerts

    async with db_manager.session() as db:
        return await resolve_quiet_alerts(db)


@shared_task
def rollup_metrics():
    """Hourly summaries of raw samples (beat: every 10 minutes; idempotent)."""
    return run_async(_rollup_metrics_async())


async def _rollup_metrics_async():
    from app.services.rollup import rollup_recent

    async with db_manager.session() as db:
        return await rollup_recent(db)


@shared_task
def detect_anomalies():
    """Statistical anomaly scan over recent metrics (beat: every 5 minutes)."""
    return run_async(_detect_anomalies_async())


async def _detect_anomalies_async():
    from app.services.anomaly import scan_anomalies

    from app.services.alerting import flush_new_alerts

    async with db_manager.session() as db:
        summary = await scan_anomalies(db)
        await db.commit()
        await flush_new_alerts(db)
        return summary


@shared_task
def cleanup_old_alerts(days: int = 30):
    """Clean up old resolved alerts."""
    run_async(_cleanup_old_alerts_async(days))


async def _cleanup_old_alerts_async(days: int):
    from sqlalchemy import delete
    
    async with db_manager.session() as db:
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        
        await db.execute(
            delete(Alert).where(
                Alert.status == AlertStatusEnum.RESOLVED,
                Alert.resolved_at < cutoff
            )
        )
        await db.commit()
        
        logger.info(f"Cleaned up alerts older than {days} days")


@shared_task
def aggregate_metrics():
    """Aggregate metrics for long-term storage."""
    run_async(_aggregate_metrics_async())


async def _aggregate_metrics_async():
    """Aggregate raw metrics into hourly/daily summaries."""
    # This would typically query Prometheus and store aggregated data
    # Placeholder for future implementation
    logger.info("Metric aggregation task executed (placeholder)")