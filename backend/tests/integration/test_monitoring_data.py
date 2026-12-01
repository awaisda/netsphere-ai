"""Metrics query API, node health and alert listing on top of polled SNMP data."""
from datetime import datetime, timedelta, timezone

import pytest

from tests.integration.test_api_flows import admin, client  # noqa: F401  (session fixtures)
from tests.integration.test_snmp_polling import COMMUNITY, FakeAgent, _node

pytestmark = pytest.mark.asyncio(loop_scope="session")


class Stressed(FakeAgent):
    async def walk(self, host, config, oid):
        if oid == "1.3.6.1.2.1.25.3.3.1.2":
            return {"1.3.6.1.2.1.25.3.3.1.2.1": 99}
        return await super().walk(host, config, oid)


async def test_metrics_query_health_and_definitions(client, admin):
    from app.core.database import db_manager
    from app.models import NetworkNode
    from app.services.polling import poll_node, set_snmp_config

    created = await _node(client, admin, "mon-data-1", "10.20.30.70")
    async with db_manager.session() as db:
        node = await db.get(NetworkNode, created["id"])
        set_snmp_config(node, {"version": "2c", "community": COMMUNITY})
        await poll_node(db, node, Stressed())

    now = datetime.now(timezone.utc)
    window = {"start": (now - timedelta(minutes=5)).isoformat(), "end": (now + timedelta(minutes=1)).isoformat()}
    got = await client.get("/monitoring/metrics", params={"node_ids": created["id"], "metric_names": "cpu_usage_percent", **window}, headers=admin)
    assert got.status_code == 200, got.text
    series = got.json()["results"]
    assert any(s["metric_name"] == "cpu_usage_percent" and s["values"][-1][1] == 99.0 for s in series)

    posted = await client.post("/monitoring/metrics", json={"node_ids": [created["id"]], "metric_names": ["device_up"], **window}, headers=admin)
    assert posted.status_code == 200

    health = (await client.get(f"/monitoring/nodes/{created['id']}/health", headers=admin)).json()
    assert health["health_score"] == 85.0 and health["status"] == "online"
    assert [issue["metric"] for issue in health["issues"]] == ["cpu_usage_percent"]
    assert health["metrics"]["cpu_usage_percent"] == 99.0

    names = {d["name"] for d in (await client.get("/monitoring/definitions", headers=admin)).json()["definitions"]}
    assert {"cpu_usage_percent", "memory_usage_percent", "device_up"} <= names


async def test_offline_node_scores_zero_and_alert_lifecycle(client, admin):
    from app.core.database import db_manager
    from app.models import NetworkNode, NodeStatusEnum
    from app.tasks.monitoring import _evaluate_alert_rules_async

    created = await _node(client, admin, "mon-offline", "10.20.30.71")
    async with db_manager.session() as db:
        (await db.get(NetworkNode, created["id"])).status = NodeStatusEnum.OFFLINE
    health = (await client.get(f"/monitoring/nodes/{created['id']}/health", headers=admin)).json()
    assert health["health_score"] == 0.0 and health["issues"][0]["message"] == "Node is offline"
    assert (await client.get(f"/monitoring/nodes/{created['id'].replace(created['id'][0], 'f', 1)}/health", headers=admin)).status_code in (200, 404)

    rule = await client.post("/monitoring/rules", json={"name": "ack-rule", "metric_name": "cpu_usage_percent", "condition": "gt", "threshold": 1, "duration_seconds": 600}, headers=admin)
    assert rule.status_code == 201
    await _evaluate_alert_rules_async()
    alerts = (await client.get("/monitoring/alerts", params={"status": "firing"}, headers=admin)).json()
    assert alerts["total"] >= 1
    alert = alerts["items"][0]
    acked = await client.post(f"/monitoring/alerts/{alert['id']}/acknowledge", headers=admin)
    assert acked.status_code == 200 and acked.json()["status"] == "acknowledged"
    filtered = await client.get("/monitoring/alerts", params={"node_id": alert["node_id"], "severity": alert["severity"]}, headers=admin)
    assert filtered.status_code == 200 and filtered.json()["total"] >= 1
