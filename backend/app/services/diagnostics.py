"""Diagnostics execution engine.

Runs network checks (ping, traceroute, DNS, TCP port, HTTP API), stores
results, and produces a summary report. Used by both the API (inline dev
execution) and the Celery task.
"""
from __future__ import annotations

import asyncio
import logging
import shutil
import socket
import sys
import time
from collections import deque
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple
from uuid import UUID

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    ConnectionStatusEnum,
    DiagnosticCheck,
    DiagnosticCheckTypeEnum,
    DiagnosticReport,
    DiagnosticResult,
    DiagnosticResultStatusEnum,
    DiagnosticRun,
    DiagnosticRunStatusEnum,
    DiagnosticSeverityEnum,
    NetworkConnection,
    NetworkNode,
)

logger = logging.getLogger(__name__)

PASS = DiagnosticResultStatusEnum.PASS
FAIL = DiagnosticResultStatusEnum.FAIL
WARNING = DiagnosticResultStatusEnum.WARNING
SKIPPED = DiagnosticResultStatusEnum.SKIPPED


async def resolve_target(db: AsyncSession, run: DiagnosticRun) -> Optional[str]:
    """Return the explicit target IP or the target node's management IP."""
    if run.target_ip:
        return str(run.target_ip)
    if run.target_node_id:
        node = await db.get(NetworkNode, run.target_node_id)
        if node is not None and node.management_ip:
            return str(node.management_ip)
    return None


def _ping_command(target: str, timeout_seconds: int) -> List[str]:
    if sys.platform == "win32":
        return ["ping", "-n", "2", "-w", str(timeout_seconds * 1000), target]
    return ["ping", "-c", "2", "-W", str(timeout_seconds), target]


def _traceroute_command(target: str, timeout_seconds: int) -> List[str]:
    if sys.platform == "win32":
        return ["tracert", "-d", "-h", "15", "-w", str(timeout_seconds * 1000), target]
    return ["traceroute", "-n", "-m", "15", "-q", "1", "-w", str(timeout_seconds), target]


async def _run_command(command: List[str], timeout_seconds: int) -> Tuple[int, str]:
    process = await asyncio.create_subprocess_exec(
        *command,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    try:
        stdout, _ = await asyncio.wait_for(process.communicate(), timeout=timeout_seconds)
    except asyncio.TimeoutError:
        process.kill()
        await process.wait()
        raise TimeoutError(f"Command timed out: {' '.join(command)}")
    return process.returncode or 0, stdout.decode(errors="replace").strip()


async def _check_ping(run: DiagnosticRun, check: DiagnosticCheck, target: str):
    if not shutil.which("ping"):
        return SKIPPED, "ping executable not available", {"target": target}
    code, output = await _run_command(_ping_command(target, check.timeout_seconds), check.timeout_seconds + 2)
    status = PASS if code == 0 else FAIL
    return status, output, {"target": target, "returncode": code, "tool": "ping"}


async def _check_traceroute(run: DiagnosticRun, check: DiagnosticCheck, target: str):
    executable = "tracert" if sys.platform == "win32" else "traceroute"
    if not shutil.which(executable):
        return SKIPPED, f"{executable} executable not available", {"target": target}
    code, output = await _run_command(
        _traceroute_command(target, check.timeout_seconds), check.timeout_seconds + 2
    )
    hops = sum(1 for line in output.splitlines() if line.strip())
    return PASS if code == 0 else FAIL, output, {"target": target, "returncode": code, "hops": hops}


async def _check_dns(run: DiagnosticRun, check: DiagnosticCheck, target: str):
    hostname = str(check.parameters.get("hostname") or target)

    def lookup() -> List[str]:
        infos = socket.getaddrinfo(hostname, None)
        return sorted({info[4][0] for info in infos})

    try:
        addresses = await asyncio.wait_for(
            asyncio.to_thread(lookup), timeout=check.timeout_seconds
        )
        return (
            PASS,
            f"Resolved {hostname} to {', '.join(addresses)}",
            {"hostname": hostname, "addresses": addresses},
        )
    except Exception as exc:
        return FAIL, f"DNS lookup failed for {hostname}: {exc}", {"hostname": hostname, "error": str(exc)}


async def _check_port(run: DiagnosticRun, check: DiagnosticCheck, target: str):
    port = int(run.target_port or check.parameters.get("port") or 80)
    started = time.perf_counter()
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(target, port), timeout=check.timeout_seconds
        )
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass
        latency = round((time.perf_counter() - started) * 1000, 2)
        return (
            PASS,
            f"TCP port {port} is open on {target} ({latency} ms)",
            {"target": target, "port": port, "latency_ms": latency},
        )
    except Exception as exc:
        return (
            FAIL,
            f"TCP port {port} is unreachable on {target}: {exc}",
            {"target": target, "port": port, "error": str(exc)},
        )


async def _check_api(run: DiagnosticRun, check: DiagnosticCheck, target: str):
    port = run.target_port or check.parameters.get("port")
    default_url = f"http://{target}:{port}/" if port else f"http://{target}/"
    url = str(check.parameters.get("url") or default_url)
    try:
        async with httpx.AsyncClient(timeout=check.timeout_seconds, follow_redirects=True) as client:
            response = await client.get(url)
        status = PASS if response.status_code < 400 else FAIL
        return (
            status,
            f"GET {url} returned HTTP {response.status_code}",
            {"url": url, "status_code": response.status_code, "elapsed_ms": response.elapsed.total_seconds() * 1000},
        )
    except Exception as exc:
        return FAIL, f"GET {url} failed: {exc}", {"url": url, "error": str(exc)}


async def _check_snmp(run: DiagnosticRun, check: DiagnosticCheck, target: str):
    """Minimal SNMP reachability probe (UDP send, no MIB walk)."""
    community = str(check.parameters.get("community", "public"))
    port = int(check.parameters.get("port", 161))
    # A get-request for sysDescr.0 (1.3.6.1.2.1.1.1.0), BER-encoded.
    payload = bytes.fromhex("302602010104067075626c6963a019020401020304020100020100300b300906052b060102010500")
    loop = asyncio.get_running_loop()
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setblocking(False)
    try:
        await loop.sock_sendto(sock, payload, (target, port))
        data = await asyncio.wait_for(loop.sock_recv(sock, 2048), timeout=check.timeout_seconds)
        return PASS, f"SNMP agent responded from {target} ({len(data)} bytes)", {"target": target, "port": port, "community": community}
    except Exception as exc:
        return FAIL, f"SNMP probe failed for {target}: {exc}", {"target": target, "port": port, "error": str(exc)}
    finally:
        sock.close()


CHECK_HANDLERS = {
    DiagnosticCheckTypeEnum.PING.value: _check_ping,
    DiagnosticCheckTypeEnum.TRACEROUTE.value: _check_traceroute,
    DiagnosticCheckTypeEnum.DNS_LOOKUP.value: _check_dns,
    DiagnosticCheckTypeEnum.PORT_CHECK.value: _check_port,
    DiagnosticCheckTypeEnum.API.value: _check_api,
    DiagnosticCheckTypeEnum.SNMP.value: _check_snmp,
}


async def execute_check(
    db: AsyncSession, run: DiagnosticRun, check: DiagnosticCheck, target: Optional[str]
) -> DiagnosticResult:
    started = time.perf_counter()
    status: DiagnosticResultStatusEnum
    output: str
    evidence: Dict[str, Any]

    check_type = check.check_type.value if hasattr(check.check_type, "value") else str(check.check_type)
    handler = CHECK_HANDLERS.get(check_type)
    if handler is None:
        status, output, evidence = SKIPPED, f"Unsupported check type: {check_type}", {}
    elif not target:
        status, output, evidence = SKIPPED, "No target IP or node was provided", {}
    else:
        try:
            status, output, evidence = await handler(run, check, target)
        except Exception as exc:  # defensive: one failing check must not stop the run
            logger.exception("Diagnostic check %s failed", check.name)
            status, output, evidence = FAIL, str(exc), {"error": str(exc)}

    result = DiagnosticResult(
        run_id=run.id,
        check_id=check.id,
        status=status,
        output=output,
        evidence=evidence,
        duration_ms=int((time.perf_counter() - started) * 1000),
    )
    db.add(result)
    await db.flush()
    return result


def _build_report(run: DiagnosticRun, results: Iterable[DiagnosticResult]) -> DiagnosticReport:
    results = list(results)
    failed = [r for r in results if r.status == FAIL]
    warnings = [r for r in results if r.status == WARNING]
    skipped = [r for r in results if r.status == SKIPPED]
    passed = [r for r in results if r.status == PASS]

    if failed:
        severity = DiagnosticSeverityEnum.CRITICAL if len(failed) > 1 else DiagnosticSeverityEnum.HIGH
        problem_summary = f"{len(failed)} of {len(results)} diagnostic checks failed"
        root_cause = failed[0].output
        solution = "Review the failing checks, verify cabling/routing/firewall rules, and retest."
    elif warnings:
        severity = DiagnosticSeverityEnum.MEDIUM
        problem_summary = f"{len(warnings)} diagnostic check(s) reported warnings"
        root_cause = warnings[0].output
        solution = "Monitor the affected metrics and investigate intermittent conditions."
    elif skipped and not passed:
        severity = DiagnosticSeverityEnum.LOW
        problem_summary = "No diagnostic checks could be executed"
        root_cause = "Required tools or targets were unavailable"
        solution = "Install the required network tools and provide a reachable target."
    else:
        severity = DiagnosticSeverityEnum.LOW
        problem_summary = "All diagnostic checks passed"
        root_cause = None
        solution = None

    affected = [node_id for node_id in (run.source_node_id, run.target_node_id) if node_id]
    confidence = 95.0 if passed and not failed else (85.0 if failed else 70.0)

    return DiagnosticReport(
        run_id=run.id,
        problem_summary=problem_summary,
        root_cause=root_cause,
        evidence={
            "total_checks": len(results),
            "passed": len(passed),
            "failed": len(failed),
            "warnings": len(warnings),
            "skipped": len(skipped),
            "results": [
                {
                    "check_id": str(result.check_id),
                    "status": result.status.value if result.status else None,
                    "duration_ms": result.duration_ms,
                    "output": result.output,
                }
                for result in results
            ],
        },
        affected_nodes=affected,
        severity=severity,
        recommended_solution=solution,
        confidence_score=confidence,
        generated_by="auto",
    )


async def run_diagnostic_run(db: AsyncSession, run_id: UUID) -> Optional[DiagnosticRun]:
    """Execute all checks for a run, persist results, and generate a report."""
    result = await db.execute(
        select(DiagnosticRun).where(DiagnosticRun.id == run_id)
    )
    run = result.scalar_one_or_none()
    if run is None:
        logger.warning("Diagnostic run %s not found", run_id)
        return None

    run.status = DiagnosticRunStatusEnum.RUNNING
    run.started_at = datetime.now(timezone.utc)
    await db.flush()

    checks_query = select(DiagnosticCheck).where(DiagnosticCheck.is_enabled.is_(True))
    if run.check_ids:
        checks_query = checks_query.where(DiagnosticCheck.id.in_(run.check_ids))
    result = await db.execute(checks_query.order_by(DiagnosticCheck.name))
    checks = list(result.scalars().all())

    target = await resolve_target(db, run)
    results: List[DiagnosticResult] = []
    for check in checks:
        results.append(await execute_check(db, run, check, target))

    report = _build_report(run, results)
    db.add(report)

    run.status = DiagnosticRunStatusEnum.COMPLETED
    run.completed_at = datetime.now(timezone.utc)
    await db.flush()

    from app.core.websocket import broadcast_event

    await broadcast_event(
        "diagnostic.completed",
        {
            "run_id": str(run.id),
            "status": run.status.value,
            "problem_summary": report.problem_summary,
            "severity": report.severity.value if report.severity else None,
        },
    )
    return run


async def shortest_path(
    db: AsyncSession, source: UUID, target: UUID
) -> Tuple[List[UUID], List[NetworkConnection]]:
    """BFS shortest path over up/degraded connections (treated as undirected)."""
    result = await db.execute(
        select(NetworkConnection).where(
            NetworkConnection.status != ConnectionStatusEnum.DOWN
        )
    )
    connections = list(result.scalars().all())

    adjacency: Dict[UUID, List[Tuple[UUID, NetworkConnection]]] = {}
    for connection in connections:
        adjacency.setdefault(connection.source_node_id, []).append(
            (connection.target_node_id, connection)
        )
        adjacency.setdefault(connection.target_node_id, []).append(
            (connection.source_node_id, connection)
        )

    queue: deque[UUID] = deque([source])
    visited = {source}
    parents: Dict[UUID, Tuple[UUID, NetworkConnection]] = {}
    while queue:
        current = queue.popleft()
        if current == target:
            break
        for neighbour, connection in adjacency.get(current, []):
            if neighbour in visited:
                continue
            visited.add(neighbour)
            parents[neighbour] = (current, connection)
            queue.append(neighbour)

    if target not in visited:
        return [], []

    path: List[UUID] = [target]
    path_connections: List[NetworkConnection] = []
    cursor = target
    while cursor != source:
        parent, connection = parents[cursor]
        path.append(parent)
        path_connections.append(connection)
        cursor = parent
    path.reverse()
    path_connections.reverse()
    return path, path_connections


async def connectivity_test(
    db: AsyncSession, source: UUID, target: UUID, port: Optional[int], protocol: str
) -> Dict[str, Any]:
    """Validate topology reachability and, when possible, probe the target."""
    path, connections = await shortest_path(db, source, target)
    if not path:
        return {
            "success": False,
            "latency_ms": None,
            "path": [],
            "hops": 0,
            "error": "No active path between the selected nodes",
        }

    total_latency = round(sum(float(connection.latency_ms or 0.0) for connection in connections), 2)

    target_node = await db.get(NetworkNode, target)
    probe_latency: Optional[float] = None
    probe_error: Optional[str] = None
    if target_node is not None and target_node.management_ip and protocol in {"tcp", "udp"} and port:
        started = time.perf_counter()
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(str(target_node.management_ip), port), timeout=3
            )
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass
            probe_latency = round((time.perf_counter() - started) * 1000, 2)
        except Exception as exc:
            probe_error = str(exc)

    if protocol == "icmp" and target_node is not None and target_node.management_ip:
        try:
            code, _ = await _run_command(_ping_command(str(target_node.management_ip), 2), 5)
            if code != 0:
                probe_error = "ICMP probe failed"
        except Exception as exc:
            probe_error = str(exc)

    success = probe_error is None
    return {
        "success": success,
        "latency_ms": probe_latency if probe_latency is not None else total_latency,
        "path": path,
        "hops": max(0, len(path) - 1),
        "error": probe_error,
    }
