"""SNMP collector: poll devices for standard-MIB metrics and discover LLDP neighbours.

Generic MIBs only (SNMPv2-MIB, IF-MIB, HOST-RESOURCES-MIB, LLDP-MIB), so any
vendor that implements them works. The network I/O lives in `PySnmpClient`; the
rest takes any object with the same `get`/`walk` methods, which is how tests run.
Credentials are never logged.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Protocol, Tuple

logger = logging.getLogger(__name__)

SYS_DESCR = "1.3.6.1.2.1.1.1.0"
SYS_UPTIME = "1.3.6.1.2.1.1.3.0"  # TimeTicks (1/100 s)
SYS_NAME = "1.3.6.1.2.1.1.5.0"
IF_DESCR = "1.3.6.1.2.1.2.2.1.2"
IF_OPER_STATUS = "1.3.6.1.2.1.2.2.1.8"  # 1 = up
IF_IN_OCTETS = "1.3.6.1.2.1.2.2.1.10"
IF_OUT_OCTETS = "1.3.6.1.2.1.2.2.1.16"
IF_HC_IN_OCTETS = "1.3.6.1.2.1.31.1.1.1.6"
IF_HC_OUT_OCTETS = "1.3.6.1.2.1.31.1.1.1.10"
HR_PROCESSOR_LOAD = "1.3.6.1.2.1.25.3.3.1.2"
HR_STORAGE_TYPE = "1.3.6.1.2.1.25.2.3.1.2"
HR_STORAGE_SIZE = "1.3.6.1.2.1.25.2.3.1.5"
HR_STORAGE_USED = "1.3.6.1.2.1.25.2.3.1.6"
HR_STORAGE_RAM = "1.3.6.1.2.1.25.2.1.2"
LLDP_REM_SYS_NAME = "1.0.8802.1.1.2.1.4.1.1.9"  # index: timeMark.localPort.remIndex
LLDP_REM_PORT_ID = "1.0.8802.1.1.2.1.4.1.1.7"


class SnmpError(Exception):
    """Device unreachable, wrong credentials, or no usable answer."""


class SnmpClient(Protocol):
    async def get(self, host: str, config: Dict[str, Any], oids: List[str]) -> Dict[str, Any]: ...
    async def walk(self, host: str, config: Dict[str, Any], oid: str) -> Dict[str, Any]: ...


@dataclass
class PollResult:
    reachable: bool
    system: Dict[str, Any] = field(default_factory=dict)
    # (metric name, value, labels); counters are returned as raw octets, rates are computed by the caller
    metrics: List[Tuple[str, float, Dict[str, str]]] = field(default_factory=list)
    error: Optional[str] = None


def _suffix(oid: str, base: str) -> str:
    return oid[len(base) + 1:] if oid.startswith(base + ".") else oid


async def _walk_or_empty(client: SnmpClient, host: str, config: Dict[str, Any], oid: str) -> Dict[str, Any]:
    try:
        return await client.walk(host, config, oid)
    except SnmpError:
        return {}


async def poll_device(client: SnmpClient, host: str, config: Dict[str, Any]) -> PollResult:
    try:
        system = await client.get(host, config, [SYS_DESCR, SYS_UPTIME, SYS_NAME])
    except SnmpError as exc:
        return PollResult(reachable=False, error=str(exc))
    metrics: List[Tuple[str, float, Dict[str, str]]] = [("device_up", 1.0, {})]
    uptime = system.get(SYS_UPTIME)
    if uptime is not None:
        metrics.append(("uptime_seconds", float(uptime) / 100.0, {}))
    info = {"sys_name": str(system.get(SYS_NAME) or ""), "sys_descr": str(system.get(SYS_DESCR) or "")[:500]}

    loads = [float(v) for v in (await _walk_or_empty(client, host, config, HR_PROCESSOR_LOAD)).values()]
    if loads:
        metrics.append(("cpu_usage_percent", sum(loads) / len(loads), {}))

    types = await _walk_or_empty(client, host, config, HR_STORAGE_TYPE)
    sizes = await _walk_or_empty(client, host, config, HR_STORAGE_SIZE)
    used = await _walk_or_empty(client, host, config, HR_STORAGE_USED)
    for oid, storage_type in types.items():
        if str(storage_type).lstrip(".") == HR_STORAGE_RAM:
            index = _suffix(oid, HR_STORAGE_TYPE)
            size, in_use = sizes.get(f"{HR_STORAGE_SIZE}.{index}"), used.get(f"{HR_STORAGE_USED}.{index}")
            if size and in_use is not None:
                metrics.append(("memory_usage_percent", 100.0 * float(in_use) / float(size), {}))
            break

    names = await _walk_or_empty(client, host, config, IF_DESCR)
    status = await _walk_or_empty(client, host, config, IF_OPER_STATUS)
    in_octets = await _walk_or_empty(client, host, config, IF_HC_IN_OCTETS) or await _walk_or_empty(client, host, config, IF_IN_OCTETS)
    out_octets = await _walk_or_empty(client, host, config, IF_HC_OUT_OCTETS) or await _walk_or_empty(client, host, config, IF_OUT_OCTETS)
    hc = any(oid.startswith(IF_HC_IN_OCTETS) for oid in in_octets)
    in_base, out_base = (IF_HC_IN_OCTETS, IF_HC_OUT_OCTETS) if hc else (IF_IN_OCTETS, IF_OUT_OCTETS)
    for oid, name in names.items():
        index = _suffix(oid, IF_DESCR)
        labels = {"interface": str(name)[:100]}
        state = status.get(f"{IF_OPER_STATUS}.{index}")
        if state is not None:
            metrics.append(("interface_oper_up", 1.0 if int(state) == 1 else 0.0, labels))
        for metric, table, base in (("interface_in_octets", in_octets, in_base), ("interface_out_octets", out_octets, out_base)):
            value = table.get(f"{base}.{index}")
            if value is not None:
                metrics.append((metric, float(value), labels))
    return PollResult(reachable=True, system=info, metrics=metrics)


def counter_rate_bps(previous: float, current: float, seconds: float, bits: int = 64) -> Optional[float]:
    """Bits/second from two octet-counter samples, tolerating one counter wrap."""
    if seconds <= 0:
        return None
    delta = current - previous
    if delta < 0:  # wrapped (or device reset: a wrap guess is only right if the gap is plausible)
        delta += 2 ** bits
    return delta * 8 / seconds


async def discover_lldp_neighbors(client: SnmpClient, host: str, config: Dict[str, Any]) -> List[Dict[str, str]]:
    """Remote system names (and the remote port) seen via LLDP; empty if LLDP is off."""
    names = await _walk_or_empty(client, host, config, LLDP_REM_SYS_NAME)
    ports = await _walk_or_empty(client, host, config, LLDP_REM_PORT_ID)
    neighbors = []
    for oid, name in names.items():
        index = _suffix(oid, LLDP_REM_SYS_NAME)  # timeMark.localPort.remIndex
        parts = index.split(".")
        neighbors.append({
            "remote_name": str(name),
            "local_port_index": parts[1] if len(parts) > 1 else "",
            "remote_port": str(ports.get(f"{LLDP_REM_PORT_ID}.{index}", "")),
        })
    return neighbors


class PySnmpClient:
    """Real transport (pysnmp, asyncio). NOT VERIFIED against hardware; see tests for the simulator run."""

    def __init__(self, timeout: float = 3.0, retries: int = 1):
        self.timeout, self.retries = timeout, retries

    @staticmethod
    def _auth(config: Dict[str, Any]):
        from pysnmp.hlapi.v3arch.asyncio import CommunityData, UsmUserData
        from pysnmp.hlapi.v3arch.asyncio import (
            usmAesCfb128Protocol, usmHMACSHAAuthProtocol, usmNoPrivProtocol,
        )

        if str(config.get("version", "2c")) == "3":
            priv = config.get("priv_key")
            return UsmUserData(
                config["username"], authKey=config.get("auth_key"), privKey=priv,
                authProtocol=usmHMACSHAAuthProtocol if config.get("auth_key") else None,
                privProtocol=usmAesCfb128Protocol if priv else usmNoPrivProtocol,
            )
        return CommunityData(config["community"], mpModel=1)

    async def _target(self, host: str):
        from pysnmp.hlapi.v3arch.asyncio import UdpTransportTarget

        return await UdpTransportTarget.create((host, 161), timeout=self.timeout, retries=self.retries)

    async def get(self, host, config, oids):
        from pysnmp.hlapi.v3arch.asyncio import ContextData, ObjectIdentity, ObjectType, SnmpEngine, get_cmd

        engine = SnmpEngine()
        try:
            error_indication, error_status, _, var_binds = await get_cmd(
                engine, self._auth(config), await self._target(host), ContextData(),
                *[ObjectType(ObjectIdentity(oid)) for oid in oids],
            )
        except Exception as exc:  # DNS/socket problems
            raise SnmpError(f"SNMP get failed: {type(exc).__name__}") from exc
        finally:
            engine.close_dispatcher()
        if error_indication or error_status:
            raise SnmpError(str(error_indication or error_status.prettyPrint()))
        return {str(name): _py(value) for name, value in var_binds}

    async def walk(self, host, config, oid):
        from pysnmp.hlapi.v3arch.asyncio import ContextData, ObjectIdentity, ObjectType, SnmpEngine, walk_cmd

        engine = SnmpEngine()
        result: Dict[str, Any] = {}
        try:
            async for error_indication, error_status, _, var_binds in walk_cmd(
                engine, self._auth(config), await self._target(host), ContextData(),
                ObjectType(ObjectIdentity(oid)), lexicographicMode=False,
            ):
                if error_indication or error_status:
                    raise SnmpError(str(error_indication or error_status.prettyPrint()))
                for name, value in var_binds:
                    result[str(name)] = _py(value)
        except SnmpError:
            raise
        except Exception as exc:
            raise SnmpError(f"SNMP walk failed: {type(exc).__name__}") from exc
        finally:
            engine.close_dispatcher()
        return result


def _py(value) -> Any:
    try:
        return int(value)
    except (TypeError, ValueError):
        return value.prettyPrint()
