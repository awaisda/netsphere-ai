"""Statistical anomaly detection: EWMA baseline + z-score. No ML on purpose (explainable, cheap).

The newest sample is compared with an exponentially weighted mean/variance of the samples
before it. Flat series use a floor on the deviation so tiny jitter never fires.
"""
from __future__ import annotations

import math
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Alert, AlertSeverityEnum, AlertStatusEnum, DeviceMetric, MetricDefinition

# metrics where "unusual vs its own history" is meaningful
ANOMALY_METRICS = ("cpu_usage_percent", "memory_usage_percent", "interface_in_bps", "interface_out_bps")
MIN_POINTS = 20
Z_THRESHOLD = 4.0
ALPHA = 0.2


def ewma_zscore(values: Sequence[float], alpha: float = ALPHA) -> Optional[Dict[str, float]]:
    """Return baseline stats and z-score of the last value, or None if there is too little history."""
    if len(values) < MIN_POINTS:
        return None
    history, latest = values[:-1], values[-1]
    mean, var = history[0], 0.0
    for value in history[1:]:
        diff = value - mean
        mean += alpha * diff
        var = (1 - alpha) * (var + alpha * diff * diff)
    std = max(math.sqrt(var), 0.05 * abs(mean), 1.0)  # floor: ignore sub-1-unit / sub-5% wiggles
    return {"mean": mean, "std": std, "z": (latest - mean) / std, "latest": latest}


async def scan_anomalies(db: AsyncSession, now: Optional[datetime] = None, hours: int = 24) -> Dict[str, int]:
    """Create alerts for anomalous series and resolve the ones that returned to normal. Caller commits."""
    now = now or datetime.now(timezone.utc)
    rows = (await db.execute(
        select(DeviceMetric.node_id, MetricDefinition.name, DeviceMetric.labels, DeviceMetric.value)
        .join(MetricDefinition, DeviceMetric.metric_definition_id == MetricDefinition.id)
        .where(MetricDefinition.name.in_(ANOMALY_METRICS), DeviceMetric.recorded_at >= now - timedelta(hours=hours),
               DeviceMetric.value.isnot(None))
        .order_by(DeviceMetric.recorded_at.asc(), DeviceMetric.id.asc())
    )).all()
    series: Dict[tuple, List[float]] = defaultdict(list)
    for node_id, name, labels, value in rows:
        series[(node_id, name, (labels or {}).get("interface", ""))].append(float(value))

    open_alerts = {
        (a.node_id, a.metric_name, (a.labels or {}).get("interface", "")): a
        for a in (await db.execute(
            select(Alert).where(Alert.status == AlertStatusEnum.FIRING, Alert.labels["source"].astext == "anomaly")
        )).scalars()
    }
    created = resolved = 0
    for key, values in series.items():
        stats = ewma_zscore(values)
        if stats is None:
            continue
        node_id, name, interface = key
        anomalous = abs(stats["z"]) >= Z_THRESHOLD
        existing = open_alerts.get(key)
        if anomalous and existing is None:
            from app.services.alerting import raise_alert

            raised = await raise_alert(db, Alert(
                node_id=node_id, metric_name=name, current_value=stats["latest"], threshold=round(stats["mean"] + Z_THRESHOLD * stats["std"], 2),
                severity=AlertSeverityEnum.WARNING, status=AlertStatusEnum.FIRING, starts_at=now,
                labels={"source": "anomaly", **({"interface": interface} if interface else {})},
                annotations={"rule_name": f"Anomaly: {name}", "baseline": round(stats["mean"], 2), "z_score": round(stats["z"], 1),
                             "explanation": f"{name} is {stats['latest']:.1f}, usually about {stats['mean']:.1f} (z={stats['z']:.1f})"},
            ))
            created += int(raised)
        elif not anomalous and existing is not None:
            existing.status, existing.resolved_at = AlertStatusEnum.RESOLVED, now
            resolved += 1
    return {"series": len(series), "created": created, "resolved": resolved}
