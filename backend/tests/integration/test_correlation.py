"""Alert correlation into incidents."""
from datetime import datetime, timedelta, timezone

import pytest

from app.services.correlation import correlate
from tests.integration.test_api_flows import admin, client  # noqa: F401  (session fixtures)

pytestmark = pytest.mark.asyncio(loop_scope="session")

T0 = datetime(2030, 1, 1, tzinfo=timezone.utc)


def _alert(i, node, metric, minutes, severity="warning"):
    return {"id": i, "node_id": node, "severity": severity, "metric_name": metric, "starts_at": T0 + timedelta(minutes=minutes)}


def test_linked_alerting_nodes_form_one_incident_with_a_root_cause():
    # core -- dist -- access1, access2 ; core is down first; an unrelated server alerts elsewhere
    names = {"core": "core", "dist": "dist", "a1": "access1", "a2": "access2", "srv": "srv"}
    links = [("core", "dist"), ("dist", "a1"), ("dist", "a2")]
    alerts = [
        _alert(1, "dist", "cpu_usage_percent", 2),
        _alert(2, "core", "device_up", 1, "critical"),
        _alert(3, "a1", "interface_oper_up", 3),
        _alert(4, "srv", "memory_usage_percent", 0),
    ]
    incidents = correlate(alerts, links, names)
    big, small = incidents[0], incidents[1]
    assert big["node_count"] == 3 and big["alert_count"] == 3 and big["severity"] == "critical"
    assert big["root_cause_candidate"]["name"] == "core" and big["root_cause_candidate"]["reason"] == "reported down/unreachable"
    assert {n["name"] for n in big["nodes"]} == {"core", "dist", "access1"}  # access2 has no alert: not in the incident
    assert small["node_count"] == 1 and small["root_cause_candidate"]["reason"] == "only affected device"
    assert big["id"] != small["id"] and correlate(alerts, links, names)[0]["id"] == big["id"]  # ids are stable


def test_unlinked_alerts_stay_separate_and_nodeless_alerts_have_no_root_cause():
    incidents = correlate([_alert(1, "x", "cpu", 0), _alert(2, "y", "cpu", 0), _alert(3, None, "synthetic", 0)], [("x", "z"), ("y", "z")], {"x": "x", "y": "y"})
    assert len(incidents) == 3  # z is not alerting, so x and y are not joined through it
    assert any(i["root_cause_candidate"] is None for i in incidents)


async def test_incidents_endpoint_groups_real_alerts(client, admin):
    from app.core.database import db_manager
    from app.models import Alert, AlertSeverityEnum, AlertStatusEnum

    async def node(name):
        return (await client.post("/topology", json={"name": name, "node_type": "router"}, headers=admin)).json()["id"]

    up, down = await node("inc-core"), await node("inc-edge")
    await client.post("/topology/connections", json={"source_node_id": up, "target_node_id": down, "connection_type": "fiber"}, headers=admin)
    async with db_manager.session() as db:
        db.add(Alert(node_id=up, metric_name="device_up", severity=AlertSeverityEnum.CRITICAL, status=AlertStatusEnum.FIRING))
        db.add(Alert(node_id=down, metric_name="cpu_usage_percent", severity=AlertSeverityEnum.WARNING, status=AlertStatusEnum.FIRING))
    body = (await client.get("/monitoring/incidents", headers=admin)).json()["incidents"]
    mine = next(i for i in body if {n["name"] for n in i["nodes"]} == {"inc-core", "inc-edge"})
    assert mine["root_cause_candidate"]["name"] == "inc-core" and mine["alert_count"] == 2 and mine["severity"] == "critical"
