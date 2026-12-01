"""Prometheus query client with a local database fallback.

The API works without a Prometheus deployment: when Prometheus is not
reachable, metric queries are served from the `device_metrics` table so the
dashboard and diagnostics keep functioning in small/dev installations.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models import DeviceMetric, MetricDefinition, NetworkNode

logger = logging.getLogger(__name__)


class PrometheusClient:
    """Small async Prometheus HTTP API client (no third-party dependency)."""

    def __init__(self) -> None:
        self._client: Optional[httpx.AsyncClient] = None

    @property
    def enabled(self) -> bool:
        return bool(settings.PROMETHEUS_URL)

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                base_url=settings.PROMETHEUS_URL.rstrip("/"),
                timeout=settings.PROMETHEUS_TIMEOUT_SECONDS,
            )
        return self._client

    async def close(self) -> None:
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()
        self._client = None

    _health: tuple = (0.0, False)  # (checked at, result): a dead Prometheus must not slow every request

    async def healthy(self) -> bool:
        if not self.enabled:
            return False
        import time

        checked_at, result = self._health
        if time.monotonic() - checked_at < (15 if result else 30):
            return result
        try:
            response = await self._get_client().get("/-/healthy", timeout=2)
            result = response.status_code == 200
        except Exception as exc:  # pragma: no cover - depends on deployment
            logger.debug("Prometheus health check failed: %s", exc)
            result = False
        self._health = (time.monotonic(), result)
        return result

    async def query_range(
        self,
        query: str,
        start: datetime,
        end: datetime,
        step: str = "1m",
        metric_name: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Run a range query and normalise the matrix result."""
        if not self.enabled:
            return []
        try:
            response = await self._get_client().get(
                "/api/v1/query_range",
                params={
                    "query": query,
                    "start": start.timestamp(),
                    "end": end.timestamp(),
                    "step": step,
                },
            )
            response.raise_for_status()
            payload = response.json()
        except Exception as exc:  # pragma: no cover - depends on deployment
            logger.warning("Prometheus query failed (%s): %s", query, exc)
            return []

        if payload.get("status") != "success":
            return []

        rows: List[Dict[str, Any]] = []
        for series in payload.get("data", {}).get("result", []):
            labels = series.get("metric", {})
            values = [
                [float(timestamp), float(value)]
                for timestamp, value in series.get("values", [])
            ]
            rows.append(
                {
                    "metric_name": metric_name or labels.get("__name__", query),
                    "labels": labels,
                    "values": values,
                }
            )
        return rows


prometheus = PrometheusClient()


def _escape_label_value(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


async def _node_instance_filter(db: AsyncSession, node_ids: List[Any]) -> Optional[str]:
    if not node_ids:
        return None
    result = await db.execute(
        select(NetworkNode.name, NetworkNode.management_ip).where(
            NetworkNode.id.in_(node_ids)
        )
    )
    names: List[str] = []
    for name, management_ip in result.all():
        names.append(name)
        if management_ip:
            names.append(management_ip)
    if not names:
        return None
    return "|".join(_escape_label_value(name) for name in names)


async def query_prometheus_metrics(
    db: AsyncSession,
    metric_names: List[str],
    start: datetime,
    end: datetime,
    step: str,
    node_ids: Optional[List[Any]] = None,
) -> List[Dict[str, Any]]:
    instance_filter = await _node_instance_filter(db, node_ids or [])
    results: List[Dict[str, Any]] = []
    for metric in metric_names:
        query = metric
        # Prometheus metric names cannot be injected; callers pass known names.
        if instance_filter:
            query = f'{metric}{{instance=~"{instance_filter}"}}'
        rows = await prometheus.query_range(
            query, start=start, end=end, step=step, metric_name=metric
        )
        results.extend(rows)
    return results


async def query_database_metrics(
    db: AsyncSession,
    metric_names: Optional[List[str]],
    start: datetime,
    end: datetime,
    node_ids: Optional[List[Any]] = None,
) -> List[Dict[str, Any]]:
    """Aggregate stored device metrics into the same matrix shape as Prometheus."""
    query = (
        select(DeviceMetric, MetricDefinition.name.label("definition_name"))
        .join(MetricDefinition, DeviceMetric.metric_definition_id == MetricDefinition.id)
        .where(DeviceMetric.recorded_at >= start, DeviceMetric.recorded_at <= end)
        .order_by(DeviceMetric.recorded_at.asc())
    )
    if metric_names:
        query = query.where(MetricDefinition.name.in_(metric_names))
    if node_ids:
        query = query.where(DeviceMetric.node_id.in_(node_ids))

    result = await db.execute(query)
    grouped: Dict[str, Dict[str, Any]] = {}
    for metric, definition_name in result.all():
        series_key = f"{definition_name}:{metric.node_id}"
        series = grouped.setdefault(
            series_key,
            {
                "metric_name": definition_name,
                "labels": {"node_id": str(metric.node_id), **(metric.labels or {})},
                "values": [],
            },
        )
        if metric.value is not None:
            series["values"].append(
                [metric.recorded_at.timestamp(), float(metric.value)]
            )
    return list(grouped.values())


async def query_metrics(
    db: AsyncSession,
    metric_names: Optional[List[str]],
    start: datetime,
    end: datetime,
    step: str = "1m",
    node_ids: Optional[List[Any]] = None,
) -> List[Dict[str, Any]]:
    """Query Prometheus first, then fall back to stored metrics."""
    resolved_names = metric_names or []
    if not resolved_names:
        result = await db.execute(
            select(MetricDefinition.name).order_by(MetricDefinition.name).limit(25)
        )
        resolved_names = list(result.scalars().all())

    from app.services.rollup import LONG_RANGE, query_rollups

    if end - start > LONG_RANGE:  # long charts: hourly rollups, never a scan over raw samples
        return await query_rollups(db, metric_names, start, end, node_ids)

    if resolved_names and await prometheus.healthy():
        rows = await query_prometheus_metrics(
            db, resolved_names, start, end, step, node_ids
        )
        if rows:
            return rows

    return await query_database_metrics(db, metric_names, start, end, node_ids)


async def latest_node_metrics(
    db: AsyncSession, node_id: Any
) -> Dict[str, float]:
    """Return the latest stored value for each metric of a node."""
    result = await db.execute(
        select(DeviceMetric, MetricDefinition.name)
        .join(MetricDefinition, DeviceMetric.metric_definition_id == MetricDefinition.id)
        .where(DeviceMetric.node_id == node_id)
        .order_by(DeviceMetric.recorded_at.desc())
        .limit(200)
    )
    latest: Dict[str, float] = {}
    for metric, name in result.all():
        if name not in latest and metric.value is not None:
            latest[name] = float(metric.value)
    return latest


def _health_from_metrics(metrics: Dict[str, float]) -> tuple[float, List[Dict[str, Any]]]:
    """Compute a 0-100 health score from common network KPIs."""
    score = 100.0
    issues: List[Dict[str, Any]] = []

    def apply(metric: str, penalty: float, threshold: float, message: str) -> None:
        nonlocal score
        value = metrics.get(metric)
        if value is None:
            return
        if value > threshold:
            score -= penalty
            issues.append(
                {
                    "metric": metric,
                    "value": value,
                    "threshold": threshold,
                    "severity": "critical" if value > threshold * 2 else "warning",
                    "message": message,
                }
            )

    apply("packet_loss_percent", 40, 1.0, "Packet loss is above 1%")
    apply("packet_loss", 40, 0.01, "Packet loss is above 1%")
    apply("latency_ms", 20, 100.0, "Latency is above 100 ms")
    apply("cpu_usage_percent", 15, 85.0, "CPU usage is above 85%")
    apply("memory_usage_percent", 15, 90.0, "Memory usage is above 90%")
    apply("interface_errors", 10, 0, "Interface errors detected")
    apply("interface_errors_per_sec", 10, 1.0, "Interface errors above 1 per second")
    apply("disk_usage_percent", 10, 90.0, "Disk usage is above 90%")

    return max(0.0, round(score, 1)), issues


async def node_health(db: AsyncSession, node: NetworkNode) -> Dict[str, Any]:
    """Build the node health payload from live metrics and status."""
    metrics = await latest_node_metrics(db, node.id)
    score, issues = _health_from_metrics(metrics)

    status = node.status.value if hasattr(node.status, "value") else str(node.status)
    if status == "offline":
        score = 0.0
        issues.append(
            {
                "metric": "status",
                "value": status,
                "severity": "critical",
                "message": "Node is offline",
            }
        )
    elif status == "degraded":
        score = min(score, 60.0)
    elif status == "maintenance":
        score = min(score, 75.0)

    return {
        "node_id": node.id,
        "health_score": score,
        "status": status,
        "metrics": metrics,
        "issues": issues,
    }


async def shutdown_prometheus() -> None:
    await prometheus.close()


def utcnow() -> datetime:
    return datetime.now(timezone.utc)
