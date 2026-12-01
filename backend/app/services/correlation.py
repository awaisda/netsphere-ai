"""Alert correlation: group open alerts into incidents using the topology.

Alerts on nodes that are linked (directly, or through other alerting nodes) belong to one
incident, because one failure (a dead uplink, a crashed core switch) typically makes
everything behind it alert. The suggested root cause is a heuristic, not a proof:
a node reported down/unreachable first, else the earliest alert, else the best-connected node.
"""
from __future__ import annotations

import hashlib
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Alert, AlertStatusEnum, NetworkConnection, NetworkNode

SEVERITY_RANK = {"info": 0, "warning": 1, "critical": 2}
DOWN_METRICS = {"device_up", "status", "interface_oper_up"}


def correlate(alerts: List[Dict[str, Any]], links: Iterable[Tuple[Any, Any]], node_names: Dict[Any, str]) -> List[Dict[str, Any]]:
    """Pure function. `alerts`: dicts with id,node_id,severity,metric_name,starts_at. `links`: (node_a, node_b)."""
    by_node: Dict[Any, List[Dict[str, Any]]] = defaultdict(list)
    for alert in alerts:
        by_node[alert["node_id"]].append(alert)  # alerts without a node become their own incident (key None)
    adjacency: Dict[Any, set] = defaultdict(set)
    degree: Dict[Any, int] = defaultdict(int)
    for a, b in links:
        degree[a] += 1
        degree[b] += 1
        if a in by_node and b in by_node and a is not None and b is not None:
            adjacency[a].add(b)
            adjacency[b].add(a)

    seen, incidents = set(), []
    for start in by_node:
        if start in seen:
            continue
        stack, component = [start], []
        while stack:
            node = stack.pop()
            if node in seen:
                continue
            seen.add(node)
            component.append(node)
            stack.extend(adjacency[node] - seen)
        members = [a for node in component for a in by_node[node]]
        earliest_per_node = {node: min(a["starts_at"] for a in by_node[node]) for node in component}
        down_nodes = [n for n in component if any(a["metric_name"] in DOWN_METRICS for a in by_node[n])]
        pool = down_nodes or component
        root: Optional[Any] = min(pool, key=lambda n: (earliest_per_node[n], -degree[n], str(n))) if start is not None else None
        severity = max((a["severity"] for a in members), key=lambda s: SEVERITY_RANK.get(s, 0))
        digest = hashlib.sha1("|".join(sorted(str(n) for n in component)).encode()).hexdigest()[:12]
        incidents.append({
            "id": digest,
            "severity": severity,
            "started_at": min(a["starts_at"] for a in members),
            "alert_count": len(members),
            "node_count": len(component),
            "nodes": [{"id": str(n), "name": node_names.get(n, "unknown")} for n in sorted(component, key=str)] if start is not None else [],
            "root_cause_candidate": ({"node_id": str(root), "name": node_names.get(root, "unknown"),
                                      "reason": "reported down/unreachable" if root in down_nodes else
                                                ("earliest alert in the group" if len(component) > 1 else "only affected device")}
                                     if root is not None else None),
            "alerts": [{"id": str(a["id"]), "node_id": str(a["node_id"]) if a["node_id"] else None, "metric": a["metric_name"],
                        "severity": a["severity"]} for a in sorted(members, key=lambda a: a["starts_at"])],
        })
    incidents.sort(key=lambda i: (-SEVERITY_RANK.get(i["severity"], 0), -i["node_count"], i["started_at"]))
    return incidents


async def open_incidents(db: AsyncSession, window_minutes: int = 120) -> List[Dict[str, Any]]:
    since = datetime.now(timezone.utc) - timedelta(minutes=window_minutes)
    rows = (await db.execute(
        select(Alert).where(Alert.status.in_([AlertStatusEnum.FIRING, AlertStatusEnum.ACKNOWLEDGED]), Alert.starts_at >= since)
    )).scalars().all()
    if not rows:
        return []
    links = [(c.source_node_id, c.target_node_id) for c in (await db.execute(select(NetworkConnection))).scalars()]
    node_ids = {a.node_id for a in rows if a.node_id}
    names = dict((await db.execute(select(NetworkNode.id, NetworkNode.name).where(NetworkNode.id.in_(node_ids)))).all()) if node_ids else {}
    alerts = [{"id": a.id, "node_id": a.node_id, "severity": a.severity.value, "metric_name": a.metric_name or "", "starts_at": a.starts_at} for a in rows]
    return correlate(alerts, links, names)
