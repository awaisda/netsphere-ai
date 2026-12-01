"""Hourly metric rollups: keep raw samples for days, summaries for over a year.

At 2,000 devices raw polling writes ~22M rows/day; long-range charts must not scan those. A rollup row
is (node, metric, interface, hour) -> avg/min/max/samples. The job is idempotent (upsert), so it can
simply re-aggregate the last few hours on every run and survives missed runs.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

LONG_RANGE = timedelta(hours=48)  # beyond this, charts read rollups instead of raw samples

_UPSERT = text("""
INSERT INTO metric_rollups_hourly (node_id, metric_definition_id, interface, bucket, avg_value, min_value, max_value, samples)
SELECT m.node_id, m.metric_definition_id, COALESCE(m.labels->>'interface', ''), date_trunc('hour', m.recorded_at),
       avg(m.value), min(m.value), max(m.value), count(*)
FROM device_metrics m
WHERE m.recorded_at >= :since AND m.recorded_at < :until AND m.value IS NOT NULL
GROUP BY 1, 2, 3, 4
ON CONFLICT (node_id, metric_definition_id, interface, bucket)
DO UPDATE SET avg_value = EXCLUDED.avg_value, min_value = EXCLUDED.min_value, max_value = EXCLUDED.max_value, samples = EXCLUDED.samples
""")


async def rollup_recent(db: AsyncSession, now: Optional[datetime] = None, hours: int = 3) -> int:
    """(Re)aggregate the last `hours` hours, including the current partial one. Returns rows written."""
    now = now or datetime.now(timezone.utc)
    until = now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    return await rollup_range(db, until - timedelta(hours=hours + 1), until)


async def rollup_range(db: AsyncSession, since: datetime, until: datetime) -> int:
    result = await db.execute(_UPSERT, {"since": since, "until": until})
    return result.rowcount or 0


async def purge_raw(db: AsyncSession, keep_days: int, now: Optional[datetime] = None) -> int:
    """Delete raw samples older than keep_days. Only hours already rolled up are removed."""
    now = now or datetime.now(timezone.utc)
    cutoff = (now - timedelta(days=keep_days)).replace(minute=0, second=0, microsecond=0)
    oldest = await db.scalar(text("SELECT min(recorded_at) FROM device_metrics"))
    if oldest is not None and oldest < cutoff:
        await rollup_range(db, oldest.replace(minute=0, second=0, microsecond=0), cutoff)  # never delete what is not summarised
    result = await db.execute(text("DELETE FROM device_metrics WHERE recorded_at < :cutoff"), {"cutoff": cutoff})
    return result.rowcount or 0


async def query_rollups(
    db: AsyncSession, metric_names: Optional[List[str]], start: datetime, end: datetime, node_ids: Optional[List[Any]] = None
) -> List[Dict[str, Any]]:
    """Same series shape as raw queries; one point per hour (the average)."""
    clauses, params = ["r.bucket >= :start", "r.bucket <= :end"], {"start": start, "end": end}
    if metric_names:
        clauses.append("d.name = ANY(:names)")
        params["names"] = list(metric_names)
    if node_ids:
        clauses.append("r.node_id = ANY(:nodes)")
        params["nodes"] = list(node_ids)
    from app.core.tenancy import current_tenant_id

    tenant = current_tenant_id.get()
    if tenant is not None:  # raw SQL bypasses the ORM tenant hook, so scope it explicitly
        clauses.append("r.node_id IN (SELECT id FROM network_nodes WHERE tenant_id = :tenant)")
        params["tenant"] = tenant
    rows = (await db.execute(text(f"""
        SELECT d.name, r.node_id, r.interface, r.bucket, r.avg_value, r.min_value, r.max_value
        FROM metric_rollups_hourly r JOIN metric_definitions d ON d.id = r.metric_definition_id
        WHERE {' AND '.join(clauses)} ORDER BY r.bucket
    """), params)).all()
    series: Dict[tuple, Dict[str, Any]] = {}
    for name, node_id, interface, bucket, avg, low, high in rows:
        key = (name, node_id, interface)
        item = series.setdefault(key, {"metric_name": name, "labels": {"node_id": str(node_id), **({"interface": interface} if interface else {})},
                                       "resolution": "1h", "values": [], "min": [], "max": []})
        item["values"].append([bucket.timestamp(), float(avg)])
        item["min"].append([bucket.timestamp(), float(low)])
        item["max"].append([bucket.timestamp(), float(high)])
    return list(series.values())
