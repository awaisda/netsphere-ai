"""Syslog pattern rules -> alerts."""
import asyncio
import socket
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.services.logrules import like_pattern, matches, validate_pattern
from tests.integration.test_api_flows import admin, client  # noqa: F401  (session fixtures)
from tests.integration.test_snmp_polling import _node

pytestmark = pytest.mark.asyncio(loop_scope="session")


def test_pattern_rules():
    assert matches("bgp*down", "BGP neighbor 10.0.0.2 went Down") and not matches("bgp*down", "ospf neighbor up")
    assert matches("login fail", "user admin LOGIN FAILED from 1.2.3.4") and matches("sw?tch", "switch1")
    assert like_pattern("100%_done*") == "%100\\%\\_done%%"  # LIKE metacharacters stay literal
    for bad in ("", "x" * 201, "*" * 3, "a*b*c*d*e*f*g*h", "?*"):
        with pytest.raises(ValueError):
            validate_pattern(bad)
    assert validate_pattern("  link down  ") == "link down"


async def _rule(client, admin, **overrides):
    body = {"name": "r", "pattern": "link down", "max_severity": 4, "min_count": 1, "window_seconds": 300, "alert_severity": "critical", **overrides}
    created = await client.post("/monitoring/log-rules", json=body, headers=admin)
    assert created.status_code == 201, created.text
    return created.json()


async def _ingest(ip, messages, severity=3):
    from app.services.syslog import store_events

    now = datetime.now(timezone.utc)
    await store_events([{"received_at": now, "source_ip": ip, "facility": 4, "severity": severity, "hostname": None, "app_name": "t", "message": m} for m in messages])


async def _alerts(rule_id):
    from app.core.database import db_manager
    from app.models import Alert

    async with db_manager.session() as db:
        return (await db.execute(select(Alert).where(Alert.labels["log_rule"].astext == rule_id))).scalars().all()


async def test_rule_fires_once_per_device_with_threshold_and_severity_filter(client, admin):
    node = (await _node(client, admin, "logrule-r1", "10.90.0.1"))["id"]
    rule = await _rule(client, admin, name="link-flap", pattern="interface*down", min_count=3, window_seconds=600)

    await _ingest("10.90.0.1", ["Interface ge-0/0/1 changed state to down"] * 2)
    assert await _alerts(rule["id"]) == []  # below the threshold
    await _ingest("10.90.0.1", ["Interface ge-0/0/1 changed state to DOWN"], severity=6)  # too chatty (info): ignored by max_severity
    assert await _alerts(rule["id"]) == []
    await _ingest("10.90.0.1", ["Interface ge-0/0/2 changed state to down"])
    alerts = await _alerts(rule["id"])
    assert len(alerts) == 1 and str(alerts[0].node_id) == node and alerts[0].severity.value == "critical"
    assert "3 log messages matching" in alerts[0].annotations["explanation"] and alerts[0].labels["source"] == "syslog"

    await _ingest("10.90.0.1", ["Interface ge-0/0/3 changed state to down"] * 3)
    assert len(await _alerts(rule["id"])) == 1  # still one open alert, no flood
    await _ingest("10.90.0.1", ["something else entirely"])
    assert len(await _alerts(rule["id"])) == 1


async def test_unknown_senders_get_their_own_alert_and_other_devices_are_independent(client, admin):
    rule = await _rule(client, admin, name="auth-fail", pattern="authentication failed", max_severity=None)
    await _ingest("10.90.7.7", ["sshd: Authentication failed for root"])  # not a known node
    await _ingest("10.90.7.8", ["sshd: authentication failed for admin"])
    alerts = await _alerts(rule["id"])
    assert len(alerts) == 2 and {a.labels["source_ip"] for a in alerts} == {"10.90.7.7", "10.90.7.8"} and all(a.node_id is None for a in alerts)


async def test_maintenance_suppresses_and_quiet_alerts_resolve(client, admin):
    from app.core.database import db_manager
    from app.services.logrules import resolve_quiet_alerts

    node = (await _node(client, admin, "logrule-r2", "10.90.0.2"))["id"]
    rule = await _rule(client, admin, name="fan-fail", pattern="fan failure", window_seconds=60)
    now = datetime.now(timezone.utc)
    window = await client.post("/monitoring/maintenance", json={"name": "fan swap", "node_id": node, "starts_at": (now - timedelta(minutes=1)).isoformat(), "ends_at": (now + timedelta(hours=1)).isoformat()}, headers=admin)
    await _ingest("10.90.0.2", ["Fan failure on slot 1"])
    assert await _alerts(rule["id"]) == []  # planned work: silent
    await client.delete(f"/monitoring/maintenance/{window.json()['id']}", headers=admin)
    await _ingest("10.90.0.2", ["Fan failure on slot 1"])
    assert len(await _alerts(rule["id"])) == 1

    async with db_manager.session() as db:  # a minute later the pattern has gone quiet -> resolved
        assert await resolve_quiet_alerts(db, now=datetime.now(timezone.utc) + timedelta(minutes=5)) >= 1
    assert (await _alerts(rule["id"]))[0].status.value == "resolved"


async def test_rule_api_validation_and_crud(client, admin):
    assert (await client.post("/monitoring/log-rules", json={"name": "bad", "pattern": "***"}, headers=admin)).status_code == 422
    assert (await client.post("/monitoring/log-rules", json={"name": "bad2", "pattern": "x", "window_seconds": 1}, headers=admin)).status_code == 422
    rule = await _rule(client, admin, name="crud-rule", pattern="power supply")
    assert (await client.post("/monitoring/log-rules", json={"name": "crud-rule", "pattern": "y"}, headers=admin)).status_code == 409
    patched = await client.patch(f"/monitoring/log-rules/{rule['id']}", json={"min_count": 5, "is_enabled": False}, headers=admin)
    assert patched.json()["min_count"] == 5 and patched.json()["is_enabled"] is False
    assert (await client.patch(f"/monitoring/log-rules/{rule['id']}", json={"pattern": "***"}, headers=admin)).status_code == 422
    await _ingest("10.90.9.9", ["Power supply 2 failed"])
    assert await _alerts(rule["id"]) == []  # disabled rules do nothing
    assert any(r["name"] == "crud-rule" for r in (await client.get("/monitoring/log-rules", headers=admin)).json()["rules"])
    assert (await client.delete(f"/monitoring/log-rules/{rule['id']}", headers=admin)).status_code == 204


async def test_end_to_end_over_real_udp(client, admin):
    from app.services.syslog import SyslogServer

    node = (await _node(client, admin, "logrule-udp", "127.0.0.1"))["id"]
    rule = await _rule(client, admin, name="udp-bgp", pattern="bgp*down", max_severity=None)
    server = SyslogServer("127.0.0.1", 0)
    port = await server.start()
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.sendto(b"<27>Dec  1 00:00:01 logrule-udp bgpd[1]: BGP neighbor 192.0.2.1 went Down", ("127.0.0.1", port))
        sock.close()
        for _ in range(40):
            await asyncio.sleep(0.25)
            found = await _alerts(rule["id"])
            if found:
                break
    finally:
        await server.stop()
    assert found and str(found[0].node_id) == node
