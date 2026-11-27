"""Domain metrics for Prometheus.

`infrastructure/prometheus/rules/netsphere.yml` alerts on these series. Gauges are
rebuilt from the database each time `/metrics` is scraped (cheap aggregate
queries), so every API worker reports the same, current values.
"""
from __future__ import annotations

import ipaddress
import logging
from datetime import datetime, timedelta, timezone

from prometheus_client import Counter, Gauge
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    AutomationJob,
    AutomationRun,
    AutomationRunStatusEnum,
    IPAddress,
    NetworkConnection,
    NetworkNode,
    SecurityAlert,
    Subnet,
)

logger = logging.getLogger(__name__)

NODE_STATUS = Gauge(
    "netsphere_node_status", "1 for the node's current status", ["node", "node_type", "status"]
)
CONNECTION_STATUS = Gauge(
    "netsphere_connection_status", "1 for the link's current status", ["connection", "source", "target", "status"]
)
SUBNET_UTILIZATION = Gauge(
    "netsphere_subnet_utilization_percent", "Allocated share of usable addresses", ["subnet", "cidr"]
)
SECURITY_ALERTS = Gauge(
    "netsphere_security_alerts", "Security alerts by severity and status", ["severity", "status"]
)
AUTOMATION_RUN_STATUS = Gauge(
    "netsphere_automation_run_status",
    "1 per active run, or per run that failed in the last hour",
    ["job", "run_id", "status"],
)
FAILED_LOGINS = Counter("netsphere_failed_logins_total", "Failed password logins")


def _value(enum_or_str) -> str:
    return getattr(enum_or_str, "value", str(enum_or_str))


async def refresh_domain_metrics(db: AsyncSession) -> None:
    nodes = (await db.execute(select(NetworkNode.id, NetworkNode.name, NetworkNode.node_type, NetworkNode.status))).all()
    names = {node_id: name for node_id, name, _, _ in nodes}
    NODE_STATUS.clear()
    for _, name, node_type, status in nodes:
        NODE_STATUS.labels(node=name, node_type=_value(node_type), status=_value(status)).set(1)

    CONNECTION_STATUS.clear()
    connections = (
        await db.execute(
            select(NetworkConnection.id, NetworkConnection.source_node_id, NetworkConnection.target_node_id, NetworkConnection.status)
        )
    ).all()
    for connection_id, source, target, status in connections:
        CONNECTION_STATUS.labels(
            connection=str(connection_id),
            source=names.get(source, str(source)),
            target=names.get(target, str(target)),
            status=_value(status),
        ).set(1)

    SUBNET_UTILIZATION.clear()
    used_by_subnet = dict(
        (await db.execute(select(IPAddress.subnet_id, func.count(IPAddress.id)).group_by(IPAddress.subnet_id))).all()
    )
    for subnet_id, name, cidr in (await db.execute(select(Subnet.id, Subnet.name, Subnet.cidr))).all():
        network = ipaddress.ip_network(str(cidr), strict=False)
        usable = network.num_addresses - (2 if network.version == 4 and network.prefixlen < 31 else 0)
        SUBNET_UTILIZATION.labels(subnet=name, cidr=str(cidr)).set(
            round(used_by_subnet.get(subnet_id, 0) / max(usable, 1) * 100, 2)
        )

    SECURITY_ALERTS.clear()
    for severity, status, count in (
        await db.execute(
            select(SecurityAlert.severity, SecurityAlert.status, func.count(SecurityAlert.id)).group_by(
                SecurityAlert.severity, SecurityAlert.status
            )
        )
    ).all():
        SECURITY_ALERTS.labels(severity=_value(severity), status=_value(status)).set(count)

    AUTOMATION_RUN_STATUS.clear()
    recent = datetime.now(timezone.utc) - timedelta(hours=1)
    active = (AutomationRunStatusEnum.RUNNING, AutomationRunStatusEnum.WAITING_APPROVAL, AutomationRunStatusEnum.PENDING)
    runs = (
        await db.execute(
            select(AutomationRun.id, AutomationRun.status, AutomationJob.name)
            .join(AutomationJob, AutomationJob.id == AutomationRun.job_id)
            .where(
                AutomationRun.status.in_(active)
                | ((AutomationRun.status == AutomationRunStatusEnum.FAILED) & (AutomationRun.completed_at >= recent))
            )
        )
    ).all()
    for run_id, status, job_name in runs:
        AUTOMATION_RUN_STATUS.labels(job=job_name, run_id=str(run_id), status=_value(status)).set(1)
