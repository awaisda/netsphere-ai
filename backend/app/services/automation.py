"""Automation job execution engine.

Executes an AutomationRun for each supported job type using the real
diagnostics / monitoring / IPAM data. Used by the API (inline fallback when no
Celery worker is available) and by the Celery task.

Dry runs: read-only job types (diagnostic, connectivity_test, validation,
report_generation) behave the same; alert_generation evaluates the rules inside
a savepoint and rolls it back, reporting what *would* fire.
"""
from __future__ import annotations

import ipaddress
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Alert,
    AlertRule,
    AlertStatusEnum,
    AutomationJob,
    AutomationRun,
    AutomationRunStatusEnum,
    DiagnosticRun,
    DiagnosticRunStatusEnum,
    IPAddress,
    NetworkConnection,
    NetworkNode,
    NodeStatusEnum,
    SecurityAlert,
    SecurityAlertStatusEnum,
    Subnet,
)

logger = logging.getLogger(__name__)


def _uuid(value: Any) -> Optional[UUID]:
    if value in (None, ""):
        return None
    try:
        return value if isinstance(value, UUID) else UUID(str(value))
    except ValueError:
        return None


def _params(job: AutomationJob, run: AutomationRun) -> Dict[str, Any]:
    # Run-time parameters override the job's defaults.
    return {**(job.parameters or {}), **(run.parameters or {})}


async def _diagnostic_job(db: AsyncSession, job: AutomationJob, run: AutomationRun) -> Dict[str, Any]:
    from app.services.diagnostics import run_diagnostic_run

    params = _params(job, run)
    targets = [_uuid(node) for node in (job.target_nodes or [])] or [_uuid(params.get("target_node_id"))]
    targets = [target for target in targets if target] or [None]
    reports: List[Dict[str, Any]] = []
    for target_node_id in targets:
        diagnostic_run = DiagnosticRun(
            name=f"Automation: {job.name}",
            description=f"Triggered by automation job {job.name}",
            source_node_id=_uuid(params.get("source_node_id")),
            target_node_id=target_node_id,
            target_ip=params.get("target_ip") if target_node_id is None else None,
            target_port=params.get("target_port"),
            check_ids=[c for c in (_uuid(x) for x in params.get("check_ids", [])) if c],
            initiated_by=run.approved_by,
            status=DiagnosticRunStatusEnum.PENDING,
        )
        db.add(diagnostic_run)
        await db.flush()
        await run_diagnostic_run(db, diagnostic_run.id)
        await db.refresh(diagnostic_run, attribute_names=["report"])
        report = diagnostic_run.report
        reports.append(
            {
                "diagnostic_run_id": str(diagnostic_run.id),
                "summary": report.problem_summary if report else None,
                "severity": report.severity.value if report and report.severity else None,
            }
        )
    summary = "; ".join(r["summary"] or "no report" for r in reports)
    return {"summary": f"{len(reports)} diagnostic run(s): {summary}", "runs": reports}


async def _connectivity_job(db: AsyncSession, job: AutomationJob, run: AutomationRun) -> Dict[str, Any]:
    from app.services.diagnostics import connectivity_test

    params = _params(job, run)
    source = _uuid(params.get("source_node_id"))
    targets = [_uuid(node) for node in (job.target_nodes or [])] or [_uuid(params.get("target_node_id"))]
    targets = [target for target in targets if target]
    if not source or not targets:
        raise ValueError("connectivity_test jobs need parameters.source_node_id and target node(s)")

    results = []
    for target in targets:
        outcome = await connectivity_test(
            db, source, target, params.get("port"), str(params.get("protocol", "tcp"))
        )
        results.append({"target": str(target), **{k: (str(v) if k == "path" else v) for k, v in outcome.items()}})
    reachable = sum(1 for result in results if result["success"])
    return {"summary": f"{reachable}/{len(results)} target(s) reachable from source", "results": results}


async def _validation_job(db: AsyncSession, job: AutomationJob, run: AutomationRun) -> Dict[str, Any]:
    """Consistency checks over topology and IPAM data."""
    findings: List[Dict[str, Any]] = []

    nodes = list((await db.execute(select(NetworkNode))).scalars().all())
    connections = list((await db.execute(select(NetworkConnection))).scalars().all())
    connected = {c.source_node_id for c in connections} | {c.target_node_id for c in connections}
    by_id = {node.id: node for node in nodes}

    for node in nodes:
        if node.id not in connected and len(nodes) > 1:
            findings.append({"type": "isolated_node", "severity": "warning", "node": node.name,
                             "detail": "Node has no connections"})
        if not node.management_ip:
            findings.append({"type": "missing_management_ip", "severity": "info", "node": node.name,
                             "detail": "No management IP; diagnostics cannot target it"})

    for connection in connections:
        for endpoint in (connection.source_node_id, connection.target_node_id):
            node = by_id.get(endpoint)
            if node and node.status == NodeStatusEnum.OFFLINE and connection.status.value == "up":
                findings.append({"type": "stale_link_status", "severity": "warning", "node": node.name,
                                 "detail": "Link marked up but endpoint node is offline"})

    # Duplicate management IPs across nodes
    seen: Dict[str, str] = {}
    for node in nodes:
        if node.management_ip:
            key = str(node.management_ip)
            if key in seen:
                findings.append({"type": "duplicate_management_ip", "severity": "critical", "node": node.name,
                                 "detail": f"{key} also used by {seen[key]}"})
            else:
                seen[key] = node.name

    # Subnet utilisation
    subnets = list((await db.execute(select(Subnet))).scalars().all())
    for subnet in subnets:
        network = ipaddress.ip_network(str(subnet.cidr), strict=False)
        capacity = max(network.num_addresses - (2 if network.version == 4 and network.prefixlen < 31 else 0), 1)
        used = await db.scalar(select(func.count(IPAddress.id)).where(IPAddress.subnet_id == subnet.id)) or 0
        utilisation = used / capacity * 100
        if utilisation >= 90:
            findings.append({"type": "subnet_exhaustion", "severity": "critical" if utilisation >= 98 else "warning",
                             "subnet": subnet.name, "detail": f"{utilisation:.1f}% of {capacity} addresses used"})

    critical = sum(1 for f in findings if f["severity"] == "critical")
    warnings = sum(1 for f in findings if f["severity"] == "warning")
    return {
        "summary": f"Validation found {len(findings)} issue(s): {critical} critical, {warnings} warning",
        "findings": findings,
    }


async def _alert_generation_job(db: AsyncSession, job: AutomationJob, run: AutomationRun) -> Dict[str, Any]:
    from app.tasks.monitoring import _evaluate_rule

    rules = list((await db.execute(select(AlertRule).where(AlertRule.is_enabled.is_(True)))).scalars().all())
    firing_before = await db.scalar(select(func.count(Alert.id)).where(Alert.status == AlertStatusEnum.FIRING)) or 0

    savepoint = await db.begin_nested()
    errors: List[str] = []
    for rule in rules:
        try:
            await _evaluate_rule(db, rule)
        except Exception as exc:  # one broken rule must not stop the others
            errors.append(f"{rule.name}: {exc}")
    await db.flush()
    firing_after = await db.scalar(select(func.count(Alert.id)).where(Alert.status == AlertStatusEnum.FIRING)) or 0
    if run.dry_run:
        await savepoint.rollback()
    else:
        await savepoint.commit()

    verb = "would change" if run.dry_run else "changed"
    return {
        "summary": f"Evaluated {len(rules)} rule(s); firing alerts {verb} {firing_before} -> {firing_after}",
        "errors": errors,
    }


async def _report_job(db: AsyncSession, job: AutomationJob, run: AutomationRun) -> Dict[str, Any]:
    node_counts = dict(
        (status.value, count)
        for status, count in (
            await db.execute(select(NetworkNode.status, func.count(NetworkNode.id)).group_by(NetworkNode.status))
        ).all()
    )
    firing = await db.scalar(select(func.count(Alert.id)).where(Alert.status == AlertStatusEnum.FIRING)) or 0
    open_security = await db.scalar(
        select(func.count(SecurityAlert.id)).where(SecurityAlert.status == SecurityAlertStatusEnum.OPEN)
    ) or 0
    diagnostic_runs = await db.scalar(select(func.count(DiagnosticRun.id))) or 0
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "nodes": node_counts,
        "firing_alerts": firing,
        "open_security_alerts": open_security,
        "diagnostic_runs": diagnostic_runs,
    }
    total_nodes = sum(node_counts.values())
    return {
        "summary": (
            f"{total_nodes} nodes ({node_counts.get('online', 0)} online), "
            f"{firing} firing alerts, {open_security} open security alerts"
        ),
        "report": report,
    }


JOB_HANDLERS = {
    "diagnostic": _diagnostic_job,
    "connectivity_test": _connectivity_job,
    "validation": _validation_job,
    "alert_generation": _alert_generation_job,
    "report_generation": _report_job,
}


async def execute_run(db: AsyncSession, run_id: UUID) -> Optional[AutomationRun]:
    """Execute a run that is pending/running (i.e. not waiting for approval)."""
    run = await db.get(AutomationRun, run_id)
    if run is None:
        logger.warning("Automation run %s not found", run_id)
        return None
    if run.status in (
        AutomationRunStatusEnum.WAITING_APPROVAL,
        AutomationRunStatusEnum.COMPLETED,
        AutomationRunStatusEnum.FAILED,
        AutomationRunStatusEnum.CANCELLED,
    ):
        return run

    job = await db.get(AutomationJob, run.job_id)
    run.status = AutomationRunStatusEnum.RUNNING
    run.started_at = run.started_at or datetime.now(timezone.utc)
    await db.flush()

    try:
        if job is None:
            raise ValueError("Automation job no longer exists")
        job_type = job.job_type.value if hasattr(job.job_type, "value") else str(job.job_type)
        handler = JOB_HANDLERS.get(job_type)
        if handler is None:
            raise ValueError(f"Unsupported job type: {job_type}")
        result = await handler(db, job, run)
        run.status = AutomationRunStatusEnum.COMPLETED
        prefix = "[dry run] " if run.dry_run else ""
        run.result_summary = prefix + str(result.get("summary", "Completed"))
        run.parameters = {**(run.parameters or {}), "_result": _jsonable(result)}
    except Exception as exc:
        logger.exception("Automation run %s failed", run_id)
        run.status = AutomationRunStatusEnum.FAILED
        run.error_message = str(exc)

    run.completed_at = datetime.now(timezone.utc)
    await db.flush()

    from app.core.websocket import broadcast_event

    await broadcast_event(
        "automation.completed",
        {"run_id": str(run.id), "job_id": str(run.job_id), "status": run.status.value,
         "summary": run.result_summary, "error": run.error_message},
    )
    return run


def _jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, (UUID, datetime)) or isinstance(value, (ipaddress.IPv4Address, ipaddress.IPv6Address)):
        return str(value)
    return value


async def execute_run_in_new_session(run_id: str) -> None:
    """Entry point for background execution (Celery task or inline asyncio task)."""
    from app.core.database import db_manager

    async with db_manager.session() as db:
        await execute_run(db, UUID(run_id))
