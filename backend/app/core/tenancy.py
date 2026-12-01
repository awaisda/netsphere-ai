"""Multi-tenancy (MVP): row-level isolation applied centrally to every ORM SELECT.

A user with `tenant_id` set (an MSP's customer) only ever sees their own devices and the data
hanging off them (links, metrics, syslog, config snapshots, alerts, status history). Users
without a tenant (the MSP's staff) see everything. The filter is added in one place - a
`do_orm_execute` hook - so a forgotten `WHERE` in a new endpoint cannot leak data.

Tenant users are limited to TENANT_RESOURCES: modules not yet tenant-aware (IPAM, security,
cloud, automation, ...) are denied to them rather than shown unfiltered.
Background tasks run without a tenant context and therefore see all data.
"""
from contextvars import ContextVar
from typing import Optional
from uuid import UUID

from sqlalchemy import event, select
from sqlalchemy.orm import Session, with_loader_criteria

current_tenant_id: ContextVar[Optional[UUID]] = ContextVar("current_tenant_id", default=None)

TENANT_RESOURCES = ("topology", "monitoring", "ai")


@event.listens_for(Session, "do_orm_execute")
def _scope_to_tenant(state) -> None:
    tenant = current_tenant_id.get()
    if tenant is None or not state.is_select:
        return
    from app.models import (
        Alert, ConfigSnapshot, DeviceMetric, MetricRollupHourly, NetworkConnection, NetworkNode, NodeStatusHistory, SyslogEvent,
    )

    own_nodes = select(NetworkNode.id).where(NetworkNode.tenant_id == tenant).scalar_subquery()
    criteria = [
        with_loader_criteria(NetworkNode, lambda cls: cls.tenant_id == tenant, include_aliases=True),
        with_loader_criteria(
            NetworkConnection,
            lambda cls: cls.source_node_id.in_(own_nodes) & cls.target_node_id.in_(own_nodes),
            include_aliases=True,
        ),
    ]
    for entity in (DeviceMetric, MetricRollupHourly, SyslogEvent, ConfigSnapshot, NodeStatusHistory, Alert):
        criteria.append(with_loader_criteria(entity, lambda cls: cls.node_id.in_(own_nodes), include_aliases=True))
    state.statement = state.statement.options(*criteria)
