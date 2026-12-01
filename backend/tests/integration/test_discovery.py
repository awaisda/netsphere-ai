"""Subnet discovery: sweep, identity guess, de-duplication, safety limits."""
import pytest

from app.services.discovery import DiscoveryError, guess_identity, hosts_of
from app.services.snmp_collector import SYS_DESCR, SYS_NAME, SnmpError
from tests.integration.test_api_flows import admin, bearer, client, login  # noqa: F401  (session fixtures)

pytestmark = pytest.mark.asyncio(loop_scope="session")


class Lab:
    """A /29 with three devices: a MikroTik router, a Cisco switch and a Linux box."""

    devices = {
        "10.77.0.1": ("RouterOS CCR2116", "edge-mt"),
        "10.77.0.2": ("Cisco IOS Software, Catalyst L3 Switch", "dist-sw"),
        "10.77.0.3": ("Linux monitoring 5.15 x86_64", "nms"),
    }

    async def get(self, host, config, oids):
        if config.get("community") != "lab" or host not in self.devices:
            raise SnmpError("timeout")
        descr, name = self.devices[host]
        return {SYS_DESCR: descr, SYS_NAME: name}


def test_range_rules():
    assert len(hosts_of("10.1.0.0/24")) == 254
    for bad, why in (("8.8.8.0/24", "private"), ("10.0.0.0/16", "too large"), ("nonsense", "Invalid"), ("fd00::/64", "IPv4")):
        with pytest.raises(DiscoveryError):
            hosts_of(bad)


def test_identity_guess():
    assert guess_identity("RouterOS CCR2116 MikroTik") == {"vendor": "Mikrotik", "node_type": "router"}
    assert guess_identity("Cisco IOS Catalyst switch")["node_type"] == "switch"
    assert guess_identity("FortiGate firewall")["node_type"] == "firewall"
    assert guess_identity("Linux box")["node_type"] == "server" and guess_identity("")["vendor"] is None


async def test_discovery_creates_new_nodes_once_and_skips_known(client, admin):
    from app.core.database import db_manager
    from app.services.discovery import discover

    known = await client.post("/topology", json={"name": "already-here", "node_type": "router", "management_ip": "10.77.0.1"}, headers=admin)
    assert known.status_code == 201
    async with db_manager.session() as db:
        first = await discover(db, "10.77.0.0/29", {"version": "2c", "community": "lab"}, Lab())
    assert first["scanned"] == 6 and first["responded"] == 3
    assert [c["name"] for c in first["created"]] == ["dist-sw", "nms"] and first["already_known"] == ["10.77.0.1"]
    assert {c["node_type"] for c in first["created"]} == {"switch", "server"}
    async with db_manager.session() as db:
        again = await discover(db, "10.77.0.0/29", {"version": "2c", "community": "lab"}, Lab())
    assert again["created"] == [] and len(again["already_known"]) == 3

    nodes = (await client.get("/topology", params={"status": "online"}, headers=admin)).json()["nodes"]
    found = next(n for n in nodes if n["name"] == "dist-sw")
    assert found["management_ip"] == "10.77.0.2" and "discovered" in found["labels"] and found["vendor"] == "Cisco"
    snmp = (await client.get(f"/topology/nodes/{found['id']}/snmp", headers=admin)).json()
    assert snmp == {"configured": True, "version": "2c"}  # ready to poll, credentials stay hidden


async def test_discover_endpoint_validates_and_needs_write(client, admin):
    body = {"cidr": "8.8.8.0/24", "snmp": {"version": "2c", "community": "x"}}
    refused = await client.post("/topology/discover", json=body, headers=admin)
    assert refused.status_code == 422 and "private" in refused.text
    unreachable = await client.post("/topology/discover", json={"cidr": "10.254.254.0/30", "snmp": {"version": "2c", "community": "x"}}, headers=admin)
    assert unreachable.status_code == 200 and unreachable.json()["created"] == []
    await client.post("/auth/register", json={"email": "disc@example.com", "username": "discviewer", "password": "Viewer-Pass-123!"})
    viewer = bearer(await login(client, "discviewer", "Viewer-Pass-123!"))
    assert (await client.post("/topology/discover", json=body, headers=viewer)).status_code == 403
