"""Poll nodes over SNMP and persist metrics, status and LLDP-discovered links."""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from uuid import uuid4
from typing import Any, Dict, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import decrypt, encrypt
from app.models import (
    ConnectionTypeEnum, DeviceMetric, MetricDefinition, NetworkConnection, NetworkNode,
    NodeStatusEnum, NodeStatusHistory,
)
from app.services.snmp_collector import (
    PollResult, PySnmpClient, SnmpClient, counter_rate_bps, discover_lldp_neighbors, poll_device,
)

logger = logging.getLogger(__name__)

METRIC_INFO = {
    "device_up": ("Device reachable via SNMP", "bool", "gauge"),
    "uptime_seconds": ("Uptime", "seconds", "gauge"),
    "cpu_usage_percent": ("CPU usage", "percent", "gauge"),
    "memory_usage_percent": ("Memory usage", "percent", "gauge"),
    "interface_oper_up": ("Interface operational state", "bool", "gauge"),
    "interface_in_bps": ("Interface inbound rate", "bps", "gauge"),
    "interface_out_bps": ("Interface outbound rate", "bps", "gauge"),
}
OCTET_TO_RATE = {"interface_in_octets": "interface_in_bps", "interface_out_octets": "interface_out_bps"}


def set_snmp_config(node: NetworkNode, config: Dict[str, Any]) -> None:
    node.snmp_config_encrypted = encrypt(json.dumps(config))


def get_snmp_config(node: NetworkNode) -> Optional[Dict[str, Any]]:
    return json.loads(decrypt(node.snmp_config_encrypted)) if node.snmp_config_encrypted else None


async def _definitions(db: AsyncSession, names) -> Dict[str, Any]:
    """Return {metric name: definition id}, creating missing ones. Safe when many pollers start at once.

    Deliberately not cached: an id cached from a transaction that later rolled back would point at a
    row that never existed.
    """
    from sqlalchemy.dialects.postgresql import insert

    names = list(set(names))
    found = dict((await db.execute(select(MetricDefinition.name, MetricDefinition.id).where(MetricDefinition.name.in_(names)))).all())
    missing = [n for n in names if n not in found]
    if missing:
        await db.execute(insert(MetricDefinition).values([
            {"id": uuid4(), "name": n, "display_name": METRIC_INFO[n][0], "unit": METRIC_INFO[n][1], "metric_type": METRIC_INFO[n][2],
             "retention_days": 30, "created_at": datetime.now(timezone.utc)} for n in missing
        ]).on_conflict_do_nothing(index_elements=["name"]))
        found.update(dict((await db.execute(select(MetricDefinition.name, MetricDefinition.id).where(MetricDefinition.name.in_(missing)))).all()))
    return found


async def poll_node(db: AsyncSession, node: NetworkNode, client: Optional[SnmpClient] = None) -> PollResult:
    """Poll one node; stores metrics, updates status/metadata. Caller commits."""
    config = get_snmp_config(node)
    if not config or not node.management_ip:
        return PollResult(reachable=False, error="SNMP is not configured for this node")
    client = client or PySnmpClient()
    now = datetime.now(timezone.utc)
    result = await poll_device(client, str(node.management_ip), config)

    previous: Dict[str, Any] = dict((node.metadata_ or {}).get("counters", {}))
    counters: Dict[str, Any] = {}
    rows = []
    for name, value, labels in result.metrics:
        if name in OCTET_TO_RATE:
            key = f"{name}|{labels.get('interface', '')}"
            counters[key] = [value, now.timestamp()]
            if key in previous:
                rate = counter_rate_bps(previous[key][0], value, now.timestamp() - previous[key][1])
                if rate is not None:
                    rows.append((OCTET_TO_RATE[name], rate, labels))
        else:
            rows.append((name, value, labels))
    if not result.reachable:
        rows.append(("device_up", 0.0, {}))
    if rows:
        definitions = await _definitions(db, {name for name, _, _ in rows})
        from sqlalchemy import insert

        # one multi-row INSERT instead of an ORM object per sample (about 3x faster at scale)
        await db.execute(insert(DeviceMetric), [
            {"node_id": node.id, "metric_definition_id": definitions[name], "value": value, "labels": labels, "recorded_at": now}
            for name, value, labels in rows
        ])

    new_status = NodeStatusEnum.ONLINE if result.reachable else NodeStatusEnum.OFFLINE
    if node.status != NodeStatusEnum.MAINTENANCE and node.status != new_status:
        db.add(NodeStatusHistory(node_id=node.id, status=new_status))
        node.status = new_status
    metadata = dict(node.metadata_ or {})
    metadata["counters"] = counters if result.reachable else previous
    metadata["last_polled_at"] = now.isoformat()
    if result.reachable:
        metadata["sys_name"], metadata["sys_descr"] = result.system["sys_name"], result.system["sys_descr"]
        metadata.pop("last_poll_error", None)
    else:
        metadata["last_poll_error"] = result.error
    node.metadata_ = metadata  # reassign: JSONB in-place changes are not tracked
    return result


async def discover_links(db: AsyncSession, node: NetworkNode, client: Optional[SnmpClient] = None) -> int:
    """Create links to already-known nodes seen via LLDP. Returns the number of new links."""
    config = get_snmp_config(node)
    if not config or not node.management_ip:
        return 0
    neighbors = await discover_lldp_neighbors(client or PySnmpClient(), str(node.management_ip), config)
    created = 0
    for neighbor in neighbors:
        remote = (await db.execute(
            select(NetworkNode).where(NetworkNode.name == neighbor["remote_name"], NetworkNode.id != node.id)
        )).scalars().first()
        if remote is None:
            continue
        exists = await db.scalar(select(NetworkConnection.id).where(
            ((NetworkConnection.source_node_id == node.id) & (NetworkConnection.target_node_id == remote.id))
            | ((NetworkConnection.source_node_id == remote.id) & (NetworkConnection.target_node_id == node.id))
        ))
        if exists:
            continue
        db.add(NetworkConnection(
            source_node_id=node.id, target_node_id=remote.id, target_interface=neighbor["remote_port"] or None,
            connection_type=ConnectionTypeEnum.ETHERNET, metadata_={"discovered_by": "lldp"},
        ))
        created += 1
        await db.flush()  # autoflush is off; make the new link visible to the next lookup
    return created
