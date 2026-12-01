"""Idempotent startup seeding: roles, default diagnostic checks, AI tool
catalogue, and (optionally) the first superuser.

Runs on every startup; each step only inserts what is missing, so it is safe
against an existing database.
"""
from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import get_password_hash, validate_password_strength
from app.models import (
    DiagnosticCheck,
    DiagnosticCheckTypeEnum,
    Role,
    User,
    UserRole,
)

logger = logging.getLogger(__name__)

DEFAULT_ROLES = [
    ("admin", "Full system access", {"*": ["*"]}),
    (
        "network_engineer",
        "Network topology, IPAM, monitoring, diagnostics",
        {
            "topology": ["read", "write"],
            "ipam": ["read", "write"],
            "monitoring": ["read", "write"],
            "diagnostics": ["read", "write"],
            "security": ["read"],
            "simulation": ["read", "write"],
            "automation": ["read", "write"],
            "cloud": ["read", "write"],
        },
    ),
    (
        "security_analyst",
        "Security monitoring, alerts, investigations",
        {
            "security": ["read", "write"],
            "monitoring": ["read"],
            "topology": ["read"],
            "diagnostics": ["read"],
        },
    ),
    (
        "tenant_admin",
        "MSP customer: manage own devices, view own monitoring, ask the assistant (tenant-scoped)",
        {"topology": ["read", "write"], "monitoring": ["read", "write"], "ai": ["read", "write"]},
    ),
    (
        "operator",
        "Read-only access to monitoring and topology",
        {
            "topology": ["read"],
            "ipam": ["read"],
            "monitoring": ["read"],
            "security": ["read"],
            "diagnostics": ["read"],
        },
    ),
    ("viewer", "Dashboard view only", {"topology": ["read"], "monitoring": ["read"]}),
]

DEFAULT_CHECKS = [
    dict(
        name="icmp_ping",
        display_name="ICMP Ping",
        category="connectivity",
        description="Sends ICMP echo requests to the target and checks for replies.",
        check_type=DiagnosticCheckTypeEnum.PING,
        timeout_seconds=5,
    ),
    dict(
        name="traceroute",
        display_name="Traceroute",
        category="connectivity",
        description="Traces the hop-by-hop route to the target (max 15 hops).",
        check_type=DiagnosticCheckTypeEnum.TRACEROUTE,
        timeout_seconds=30,
    ),
    dict(
        name="dns_resolution",
        display_name="DNS Resolution",
        category="dns",
        description="Resolves the target (or the configured hostname) through the system resolver.",
        check_type=DiagnosticCheckTypeEnum.DNS_LOOKUP,
        timeout_seconds=5,
    ),
    dict(
        name="tcp_port",
        display_name="TCP Port Reachability",
        category="connectivity",
        description="Opens a TCP connection to the run's target port (default 80).",
        check_type=DiagnosticCheckTypeEnum.PORT_CHECK,
        parameters={"port": 80},
        timeout_seconds=5,
    ),
    dict(
        name="http_health",
        display_name="HTTP Health",
        category="application",
        description="Performs an HTTP GET against the target and expects a non-error status.",
        check_type=DiagnosticCheckTypeEnum.API,
        timeout_seconds=10,
    ),
    dict(
        name="snmp_probe",
        display_name="SNMP Probe",
        category="management",
        description="Sends an SNMP GET for sysDescr.0 and waits for an agent response.",
        check_type=DiagnosticCheckTypeEnum.SNMP,
        parameters={"community": "public", "port": 161},
        timeout_seconds=3,
        is_enabled=False,  # opt-in: most targets don't run an SNMP agent
    ),
]


async def seed_roles(db: AsyncSession) -> None:
    existing = {role.name: role for role in (await db.execute(select(Role))).scalars().all()}
    for name, description, permissions in DEFAULT_ROLES:
        role = existing.get(name)
        if role is None:
            db.add(Role(name=name, description=description, permissions=permissions))
        else:
            # Add resources introduced by newer releases without dropping custom edits.
            merged = dict(role.permissions or {})
            changed = False
            for resource, actions in permissions.items():
                if resource not in merged:
                    merged[resource] = actions
                    changed = True
            if changed:
                role.permissions = merged
    await db.flush()


async def seed_diagnostic_checks(db: AsyncSession) -> None:
    existing = set((await db.execute(select(DiagnosticCheck.name))).scalars().all())
    for check in DEFAULT_CHECKS:
        if check["name"] not in existing:
            db.add(DiagnosticCheck(**{"parameters": {}, "is_enabled": True, **check}))
    await db.flush()


async def seed_first_superuser(db: AsyncSession) -> None:
    """Create FIRST_SUPERUSER_* from the environment when no superuser exists yet."""
    if not (settings.FIRST_SUPERUSER_EMAIL and settings.FIRST_SUPERUSER_PASSWORD):
        return
    has_superuser = (
        await db.execute(select(User.id).where(User.is_superuser.is_(True)).limit(1))
    ).scalar_one_or_none()
    if has_superuser:
        return

    errors = validate_password_strength(settings.FIRST_SUPERUSER_PASSWORD)
    if errors:
        logger.error("FIRST_SUPERUSER_PASSWORD rejected: %s", "; ".join(errors))
        return

    user = User(
        email=settings.FIRST_SUPERUSER_EMAIL,
        username=settings.FIRST_SUPERUSER_USERNAME,
        password_hash=get_password_hash(settings.FIRST_SUPERUSER_PASSWORD),
        full_name="Administrator",
        is_superuser=True,
        is_active=True,
    )
    db.add(user)
    await db.flush()
    admin_role = (await db.execute(select(Role).where(Role.name == "admin"))).scalar_one_or_none()
    if admin_role:
        db.add(UserRole(user_id=user.id, role_id=admin_role.id))
    await db.flush()
    logger.info("Created first superuser %s", settings.FIRST_SUPERUSER_USERNAME)


# (name, metric, condition, threshold, duration s, severity): a useful network out of the box
DEFAULT_ALERT_RULES = [
    ("Device unreachable", "device_up", "lt", 1, 120, "critical"),
    ("High CPU", "cpu_usage_percent", "gt", 85, 300, "warning"),
    ("High memory", "memory_usage_percent", "gt", 90, 300, "warning"),
    ("Interface saturated", "interface_in_util_percent", "gt", 90, 300, "warning"),
    ("Interface errors", "interface_errors_per_sec", "gt", 5, 300, "warning"),
    ("BGP session down", "bgp_peer_up", "lt", 1, 120, "critical"),
    ("OSPF neighbour down", "ospf_neighbor_full", "lt", 1, 120, "critical"),
]


async def seed_default_alert_rules(db: AsyncSession) -> None:
    """Only on a fresh install: never re-adds rules an operator deleted or changed."""
    from app.models import AlertRule

    if not settings.SEED_DEFAULT_ALERT_RULES or (await db.execute(select(AlertRule.id).limit(1))).first():
        return
    for name, metric, condition, threshold, duration, severity in DEFAULT_ALERT_RULES:
        db.add(AlertRule(name=name, metric_name=metric, condition=condition, threshold=threshold,
                         duration_seconds=duration, severity=severity, description="Starter rule: edit or delete freely."))
    await db.flush()


async def seed_all(db: AsyncSession) -> None:
    from app.services.ai_assistant import ensure_tool_registry

    await seed_roles(db)
    await seed_diagnostic_checks(db)
    await ensure_tool_registry(db)
    await seed_first_superuser(db)
    await seed_default_alert_rules(db)
    await db.commit()
