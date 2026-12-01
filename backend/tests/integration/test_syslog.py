"""Syslog parsing and a real UDP round-trip into the API."""
import asyncio
import socket

import pytest

from app.services.syslog import MAX_MESSAGE, parse_syslog
from tests.integration.test_api_flows import admin, client  # noqa: F401  (session fixtures)
from tests.integration.test_snmp_polling import _node

pytestmark = pytest.mark.asyncio(loop_scope="session")


def test_parses_rfc3164_and_rfc5424_and_rejects_garbage():
    old = parse_syslog(b"<34>Oct 11 22:14:15 core-r1 sshd[123]: Failed password for root from 10.0.0.9")
    assert old == {"facility": 4, "severity": 2, "hostname": "core-r1", "app_name": "sshd",
                   "message": "Failed password for root from 10.0.0.9"}
    new = parse_syslog(b"<165>1 2026-01-02T03:04:05Z edge-gw bgpd 99 ID47 [x@1 a=\"b\"] BGP neighbor 10.1.1.1 Down")
    assert (new["facility"], new["severity"], new["hostname"], new["app_name"]) == (20, 5, "edge-gw", "bgpd")
    assert new["message"] == "BGP neighbor 10.1.1.1 Down"
    assert parse_syslog(b"hello world") is None and parse_syslog(b"<999>x") is None
    bare = parse_syslog(b"<13>just text")
    assert bare["severity"] == 5 and bare["message"] == "just text"


def test_message_is_sanitised_and_truncated():
    nasty = parse_syslog(b"<13>Oct  1 00:00:00 h app: bad\x00\x07chars " + b"x" * 5000)
    assert "\x00" not in nasty["message"] and "\x07" not in nasty["message"]
    assert len(nasty["message"]) == MAX_MESSAGE


async def test_udp_messages_are_stored_linked_to_nodes_and_searchable(client, admin):
    from app.services.syslog import SyslogServer

    node = await _node(client, admin, "syslog-r1", "127.0.0.1")
    assert node  # management_ip below ties 127.0.0.1 to this node
    await client.patch(f"/topology/nodes/{node['id']}", json={"management_ip": "127.0.0.1"}, headers=admin)

    server = SyslogServer("127.0.0.1", 0)
    port = await server.start()
    try:
        sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        for payload in (
            b"<27>Oct 11 22:14:15 syslog-r1 link[1]: Interface ge-0/0/1 changed state to down",
            b"<14>Oct 11 22:14:16 syslog-r1 cron[2]: job started 100%_done",
            b"not syslog at all",
        ):
            sender.sendto(payload, ("127.0.0.1", port))
        sender.close()
        for _ in range(40):  # writer flushes every 0.5s
            await asyncio.sleep(0.25)
            got = await client.get("/monitoring/syslog", params={"node_id": node["id"]}, headers=admin)
            if got.json()["total"] >= 2:
                break
    finally:
        await server.stop()

    body = got.json()
    assert body["total"] == 2, body  # the garbage datagram was dropped
    assert {item["node_id"] for item in body["items"]} == {node["id"]}
    errors = (await client.get("/monitoring/syslog", params={"node_id": node["id"], "max_severity": 3}, headers=admin)).json()
    assert [item["severity"] for item in errors["items"]] == [3]
    assert "changed state to down" in errors["items"][0]["message"]
    # '%' and '_' are literals in search, not wildcards.
    assert (await client.get("/monitoring/syslog", params={"q": "100%_done"}, headers=admin)).json()["total"] == 1
    assert (await client.get("/monitoring/syslog", params={"q": "%"}, headers=admin)).json()["total"] == 1
    assert (await client.get("/monitoring/syslog", params={"q": "link["}, headers=admin)).status_code == 200


async def test_syslog_read_needs_monitoring_permission(client):
    assert (await client.get("/monitoring/syslog")).status_code in (401, 403)
