"""Discover devices in a private subnet by SNMP and add the new ones to the topology."""
from __future__ import annotations

import asyncio
import ipaddress
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import NetworkNode, NodeStatusEnum, NodeTypeEnum
from app.services.polling import set_snmp_config
from app.services.snmp_collector import SYS_DESCR, SYS_NAME, SnmpClient, SnmpError

MAX_HOSTS = 1024  # /22
VENDORS = ("mikrotik", "cisco", "juniper", "arista", "ubiquiti", "fortinet", "palo alto", "huawei", "hp", "dell", "linux")


class DiscoveryError(ValueError):
    pass


def hosts_of(cidr: str) -> List[str]:
    """Hosts of a private network, capped. Refuses public ranges: this server must not become a scanner."""
    try:
        network = ipaddress.ip_network(cidr, strict=False)
    except ValueError as exc:
        raise DiscoveryError(f"Invalid CIDR: {exc}") from exc
    if network.version != 4:
        raise DiscoveryError("Only IPv4 discovery is supported")
    if not (network.is_private or network.is_link_local):
        raise DiscoveryError("Only private address ranges can be scanned")
    if network.num_addresses > MAX_HOSTS:
        raise DiscoveryError(f"Range too large: at most {MAX_HOSTS} addresses (a /22)")
    return [str(ip) for ip in network.hosts()]


def guess_identity(descr: str) -> Dict[str, Optional[str]]:
    lowered = descr.lower()
    vendor = next((v.title() if v != "hp" else "HP" for v in VENDORS if v in lowered), None)
    if any(word in lowered for word in ("firewall", "fortigate", "pan-os", "asa")):
        kind = NodeTypeEnum.FIREWALL
    elif any(word in lowered for word in ("switch", "catalyst", "nexus", "procurve")):
        kind = NodeTypeEnum.SWITCH
    elif any(word in lowered for word in ("linux", "windows", "ubuntu", "debian", "freebsd")) and "router" not in lowered:
        kind = NodeTypeEnum.SERVER
    else:
        kind = NodeTypeEnum.ROUTER
    return {"vendor": vendor, "node_type": kind.value}


async def discover(
    db: AsyncSession, cidr: str, snmp_config: Dict[str, Any], client: SnmpClient, concurrency: int = 50, created_by=None, tenant_id=None
) -> Dict[str, Any]:
    hosts = hosts_of(cidr)
    gate = asyncio.Semaphore(concurrency)
    answers: Dict[str, Dict[str, Any]] = {}

    async def probe(host: str) -> None:
        async with gate:
            try:
                answers[host] = await client.get(host, snmp_config, [SYS_DESCR, SYS_NAME])
            except SnmpError:
                pass

    await asyncio.gather(*(probe(host) for host in hosts))

    known = {str(ip) for ip in (await db.execute(select(NetworkNode.management_ip).where(NetworkNode.management_ip.isnot(None)))).scalars()}
    names = {name.lower() for name in (await db.execute(select(NetworkNode.name))).scalars()}
    created, skipped = [], []
    for host in sorted(answers, key=lambda h: tuple(int(p) for p in h.split("."))):
        if host in known:
            skipped.append(host)
            continue
        descr, sys_name = str(answers[host].get(SYS_DESCR) or ""), str(answers[host].get(SYS_NAME) or "").strip()
        name = sys_name[:200] or f"device-{host}"
        if name.lower() in names:
            name = f"{name}-{host}"
        names.add(name.lower())
        identity = guess_identity(descr)
        node = NetworkNode(
            name=name, node_type=NodeTypeEnum(identity["node_type"]), vendor=identity["vendor"], management_ip=host,
            status=NodeStatusEnum.ONLINE, metadata_={"discovered_by": "snmp-sweep", "sys_descr": descr[:500]}, labels=["discovered"],
            created_by=created_by, tenant_id=tenant_id,
        )
        set_snmp_config(node, snmp_config)
        db.add(node)
        created.append({"ip": host, "name": name, "vendor": identity["vendor"], "node_type": identity["node_type"]})
    return {"scanned": len(hosts), "responded": len(answers), "created": created, "already_known": skipped}
