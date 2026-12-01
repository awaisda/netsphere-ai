"""Service report for a period: what an MSP sends its customer every week.

Built only from ORM queries, so tenant users automatically get a report about their own devices.
All device-supplied text is HTML-escaped in the printable version.
"""
from __future__ import annotations

import html
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Alert, ConfigSnapshot, MaintenanceWindow, MetricDefinition, MetricRollupHourly, NetworkNode, NodeStatusEnum,
)
from app.services.correlation import open_incidents


async def build_report(db: AsyncSession, days: int = 7, now: Optional[datetime] = None) -> Dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    since = now - timedelta(days=days)

    total = await db.scalar(select(func.count()).select_from(NetworkNode)) or 0
    by_status = {s.value if hasattr(s, "value") else s: n for s, n in (await db.execute(
        select(NetworkNode.status, func.count()).group_by(NetworkNode.status)
    )).all()}

    def metric_avg(name: str):
        return (select(MetricRollupHourly.node_id, func.avg(MetricRollupHourly.avg_value).label("v"))
                .join(MetricDefinition, MetricDefinition.id == MetricRollupHourly.metric_definition_id)
                .where(MetricDefinition.name == name, MetricRollupHourly.bucket >= since)
                .group_by(MetricRollupHourly.node_id))

    up = metric_avg("device_up").subquery()
    availability = await db.scalar(select(func.avg(up.c.v))) if total else None
    per_node_up = {nid: float(v) for nid, v in (await db.execute(select(up.c.node_id, up.c.v))).all()}
    cpu = metric_avg("cpu_usage_percent").subquery()
    busiest = (await db.execute(
        select(NetworkNode.name, cpu.c.v).join(cpu, cpu.c.node_id == NetworkNode.id).order_by(cpu.c.v.desc()).limit(5)
    )).all()
    names = dict((await db.execute(select(NetworkNode.id, NetworkNode.name))).all())
    least_available = sorted(((names[n], v) for n, v in per_node_up.items() if n in names and v < 0.999), key=lambda x: x[1])[:5]

    alerts = (await db.execute(select(Alert).where(Alert.starts_at >= since))).scalars().all()
    sev: Dict[str, int] = {}
    noisy: Dict[str, int] = {}
    repair_minutes = []
    for a in alerts:
        sev[a.severity.value] = sev.get(a.severity.value, 0) + 1
        noisy[a.metric_name or "unknown"] = noisy.get(a.metric_name or "unknown", 0) + 1
        if a.resolved_at:
            repair_minutes.append((a.resolved_at - a.starts_at).total_seconds() / 60)

    snapshots = (await db.execute(select(ConfigSnapshot.node_id, func.count()).where(ConfigSnapshot.taken_at >= since).group_by(ConfigSnapshot.node_id))).all()
    config_changes = sum(max(0, n - 1) for _, n in snapshots)  # the first snapshot is a baseline, not a change
    windows = await db.scalar(select(func.count()).select_from(MaintenanceWindow).where(MaintenanceWindow.starts_at >= since)) or 0

    return {
        "period": {"days": days, "from": since.isoformat(), "to": now.isoformat()},
        "devices": {"total": total, "by_status": by_status, "online_percent": round(100 * by_status.get(NodeStatusEnum.ONLINE.value, 0) / total, 1) if total else None},
        "availability_percent": round(float(availability) * 100, 2) if availability is not None else None,
        "least_available": [{"name": n, "availability_percent": round(v * 100, 2)} for n, v in least_available],
        "busiest_cpu": [{"name": n, "avg_cpu_percent": round(float(v), 1)} for n, v in busiest],
        "alerts": {"total": len(alerts), "by_severity": sev,
                   "top_metrics": sorted(noisy.items(), key=lambda kv: -kv[1])[:5],
                   "mean_time_to_resolve_minutes": round(sum(repair_minutes) / len(repair_minutes), 1) if repair_minutes else None},
        "open_incidents": len(await open_incidents(db, window_minutes=1440)),
        "config_changes": config_changes,
        "maintenance_windows": windows,
    }


def render_html(report: Dict[str, Any], title: str = "Network service report") -> str:
    e = html.escape

    def rows(items, fmt):
        return "".join(f"<tr>{fmt(i)}</tr>" for i in items) or '<tr><td colspan="2">Nothing to report</td></tr>'

    devices, alerts = report["devices"], report["alerts"]
    avail = report["availability_percent"]
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{e(title)}</title>
<style>body{{font:15px/1.5 system-ui,sans-serif;max-width:820px;margin:2rem auto;padding:0 1rem;color:#1c2430}}
h1{{margin-bottom:0}} .sub{{color:#5b6675;margin-top:.2rem}} .kpis{{display:flex;gap:1rem;flex-wrap:wrap;margin:1.5rem 0}}
.kpi{{flex:1;min-width:150px;border:1px solid #d9dee6;border-radius:8px;padding:.8rem 1rem}} .kpi b{{display:block;font-size:1.6rem}}
table{{border-collapse:collapse;width:100%;margin:.5rem 0 1.5rem}} td,th{{border-bottom:1px solid #e6e9ef;padding:.4rem .5rem;text-align:left}}
@media print{{body{{margin:0}}}}</style></head><body>
<h1>{e(title)}</h1><p class="sub">Last {report['period']['days']} days, generated {e(report['period']['to'][:16].replace('T', ' '))} UTC</p>
<div class="kpis">
<div class="kpi"><b>{'n/a' if avail is None else f'{avail}%'}</b>Average availability</div>
<div class="kpi"><b>{devices['total']}</b>Devices monitored</div>
<div class="kpi"><b>{alerts['total']}</b>Alerts raised</div>
<div class="kpi"><b>{report['config_changes']}</b>Configuration changes</div>
<div class="kpi"><b>{report['open_incidents']}</b>Open incidents</div></div>
<h2>Least available devices</h2><table>{rows(report['least_available'], lambda i: f"<td>{e(i['name'])}</td><td>{i['availability_percent']}%</td>")}</table>
<h2>Busiest devices (average CPU)</h2><table>{rows(report['busiest_cpu'], lambda i: f"<td>{e(i['name'])}</td><td>{i['avg_cpu_percent']}%</td>")}</table>
<h2>Alerts</h2><table>{rows(alerts['by_severity'].items(), lambda i: f"<td>{e(str(i[0]))}</td><td>{i[1]}</td>")}</table>
<p>Mean time to resolve: {'n/a' if alerts['mean_time_to_resolve_minutes'] is None else f"{alerts['mean_time_to_resolve_minutes']} minutes"}.
Planned maintenance windows: {report['maintenance_windows']}.</p></body></html>"""
