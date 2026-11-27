"""Simulation lab orchestration.

Docker Engine is used when available; otherwise deployments are recorded as
simulated so the UI and API remain fully functional on developer machines.
Mininet topologies are always recorded as simulated unless a Mininet-capable
worker is used (it requires privileged containers / host networking).
"""
from __future__ import annotations

import asyncio
import logging
import shutil
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.core.config import settings
from app.models import NetworkImpairment, SimulationEngineEnum, SimulationTopology

logger = logging.getLogger(__name__)


class SimulationError(RuntimeError):
    pass


def _normalise_definition(definition: Dict[str, Any]) -> Dict[str, Any]:
    """Accept common topology formats and return nodes/links lists."""
    nodes = definition.get("nodes") or definition.get("devices") or []
    links = definition.get("links") or definition.get("connections") or []
    if not isinstance(nodes, list):
        raise SimulationError("topology_definition.nodes must be a list")
    if not isinstance(links, list):
        raise SimulationError("topology_definition.links must be a list")
    if len(nodes) > 100:
        raise SimulationError("A simulation may contain at most 100 nodes")
    return {"nodes": nodes, "links": links}


def _network_name(topology: SimulationTopology) -> str:
    return f"{settings.SIMULATION_DOCKER_NETWORK}-{str(topology.id)[:8]}"


async def _docker_available() -> bool:
    if not shutil.which("docker"):
        return False
    try:
        process = await asyncio.create_subprocess_exec(
            "docker", "info",
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        await asyncio.wait_for(process.wait(), timeout=5)
        return process.returncode == 0
    except Exception:
        return False


async def _run_docker(*args: str, timeout: float = 20.0) -> tuple[int, str]:
    process = await asyncio.create_subprocess_exec(
        "docker", *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    try:
        stdout, _ = await asyncio.wait_for(process.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        process.kill()
        await process.wait()
        raise SimulationError(f"docker {' '.join(args)} timed out")
    return process.returncode or 0, stdout.decode(errors="replace").strip()


class SimulationManager:
    async def deploy(self, topology: SimulationTopology) -> Dict[str, Any]:
        """Deploy a topology and return deployment details."""
        definition = _normalise_definition(topology.topology_definition or {})
        network_name = _network_name(topology)

        if topology.engine == SimulationEngineEnum.MININET:
            return {
                "mode": "simulated",
                "engine": "mininet",
                "network": network_name,
                "nodes": [
                    {
                        "name": str(node.get("name") or f"node-{index}"),
                        "type": node.get("type", "host"),
                        "status": "running",
                    }
                    for index, node in enumerate(definition["nodes"])
                ],
                "links": definition["links"],
                "note": "Mininet deployment recorded in simulated mode",
                "deployed_at": datetime.now(timezone.utc).isoformat(),
            }

        if not await _docker_available():
            return {
                "mode": "simulated",
                "engine": "docker",
                "network": network_name,
                "nodes": [
                    {
                        "name": str(node.get("name") or f"node-{index}"),
                        "type": node.get("type", "container"),
                        "status": "running",
                    }
                    for index, node in enumerate(definition["nodes"])
                ],
                "links": definition["links"],
                "note": "Docker Engine not available; topology simulated",
                "deployed_at": datetime.now(timezone.utc).isoformat(),
            }

        # Idempotently create the bridge network.
        code, output = await _run_docker("network", "inspect", network_name)
        if code != 0:
            code, output = await _run_docker("network", "create", network_name)
            if code != 0:
                raise SimulationError(f"Could not create docker network: {output}")

        containers: List[Dict[str, Any]] = []
        for index, node in enumerate(definition["nodes"]):
            name = str(node.get("name") or f"node-{index}")
            image = str(node.get("image") or "alpine:3.20")
            container_name = f"{network_name}-{name}".replace("_", "-")[:63]
            code, output = await _run_docker(
                "run", "-d", "--rm",
                "--name", container_name,
                "--network", network_name,
                "--label", f"netsphere.topology={topology.id}",
                image,
                "sleep", "infinity",
                timeout=120.0,
            )
            containers.append(
                {
                    "name": name,
                    "container": container_name,
                    "image": image,
                    "status": "running" if code == 0 else "error",
                    "detail": None if code == 0 else output,
                }
            )

        return {
            "mode": "docker",
            "engine": "docker",
            "network": network_name,
            "nodes": containers,
            "links": definition["links"],
            "deployed_at": datetime.now(timezone.utc).isoformat(),
        }

    async def destroy(self, topology: SimulationTopology) -> Dict[str, Any]:
        details = topology.deploy_details or {}
        network_name = details.get("network") or _network_name(topology)
        removed: List[str] = []
        errors: List[str] = []

        if details.get("mode") == "docker" and await _docker_available():
            for node in details.get("nodes", []):
                container = node.get("container")
                if not container:
                    continue
                code, output = await _run_docker("rm", "-f", container)
                if code == 0:
                    removed.append(container)
                else:
                    errors.append(output)
            code, output = await _run_docker("network", "rm", network_name)
            if code == 0:
                removed.append(network_name)
            elif "No such network" not in output:
                errors.append(output)

        return {
            "mode": details.get("mode", "simulated"),
            "network": network_name,
            "removed": removed,
            "errors": errors,
            "destroyed_at": datetime.now(timezone.utc).isoformat(),
        }

    async def apply_impairment(
        self, topology: SimulationTopology, impairment: NetworkImpairment
    ) -> Dict[str, Any]:
        """Apply an impairment to deployed containers when possible."""
        details = topology.deploy_details or {}
        target = impairment.target or {}
        node_name = str(target.get("node") or target.get("container") or "")
        applied: List[str] = []
        errors: List[str] = []

        container = None
        for node in details.get("nodes", []):
            if node.get("name") == node_name or node.get("container") == node_name:
                container = node.get("container")
                break

        if details.get("mode") != "docker" or not container or not await _docker_available():
            return {
                "mode": "simulated",
                "container": container or node_name or None,
                "type": impairment.type.value if hasattr(impairment.type, "value") else str(impairment.type),
                "parameters": impairment.parameters,
                "applied": ["simulated-impairment"],
                "errors": [],
            }

        impairment_type = impairment.type.value if hasattr(impairment.type, "value") else str(impairment.type)
        commands: List[List[str]] = []
        if impairment_type == "latency":
            delay = f"{int(impairment.parameters.get('latency_ms', 100))}ms"
            commands.append(["tc", "qdisc", "add", "dev", "eth0", "root", "netem", "delay", delay])
        elif impairment_type == "packet_loss":
            loss = f"{float(impairment.parameters.get('loss_percent', 5))}%"
            commands.append(["tc", "qdisc", "add", "dev", "eth0", "root", "netem", "loss", loss])
        elif impairment_type == "bandwidth_limit":
            rate = str(impairment.parameters.get("rate", "1mbit"))
            commands.append(["tc", "qdisc", "add", "dev", "eth0", "root", "tbf", "rate", rate, "burst", "32kbit", "latency", "400ms"])
        elif impairment_type == "partition":
            commands.append(["ip", "link", "set", "eth0", "down"])

        for command in commands:
            code, output = await _run_docker("exec", container, *command, timeout=30.0)
            if code == 0:
                applied.append(" ".join(command))
            else:
                errors.append(output)

        return {
            "mode": "docker",
            "container": container,
            "type": impairment_type,
            "parameters": impairment.parameters,
            "applied": applied,
            "errors": errors,
        }


simulation_manager = SimulationManager()
