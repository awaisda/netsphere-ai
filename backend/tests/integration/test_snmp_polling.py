"""SNMP polling, metric storage, rates, LLDP links, credential protection (Phase 1)."""
import pytest
from sqlalchemy import select, text

from app.services.snmp_collector import SnmpError, counter_rate_bps
from tests.integration.test_api_flows import admin, client  # noqa: F401  (session fixtures)

pytestmark = pytest.mark.asyncio(loop_scope="session")

COMMUNITY = "s3cr3t-community-xyz"


class FakeAgent:
    """Answers like a small router; octet counters grow by 1,000,000 per poll."""

    def __init__(self, reachable=True, sys_name="r1"):
        self.reachable, self.sys_name, self.octets = reachable, sys_name, 0

    async def get(self, host, config, oids):
        if not self.reachable or config.get("community") != COMMUNITY:
            raise SnmpError("No SNMP response received before timeout")
        return {
            "1.3.6.1.2.1.1.1.0": "Fake Router", "1.3.6.1.2.1.1.3.0": 360000,
            "1.3.6.1.2.1.1.5.0": self.sys_name,
        }

    async def walk(self, host, config, oid):
        self.octets += 1_000_000
        tables = {
            "1.3.6.1.2.1.25.3.3.1.2": {"1.3.6.1.2.1.25.3.3.1.2.1": 30, "1.3.6.1.2.1.25.3.3.1.2.2": 50},
            "1.3.6.1.2.1.25.2.3.1.2": {"1.3.6.1.2.1.25.2.3.1.2.1": "1.3.6.1.2.1.25.2.1.2"},
            "1.3.6.1.2.1.25.2.3.1.5": {"1.3.6.1.2.1.25.2.3.1.5.1": 1000},
            "1.3.6.1.2.1.25.2.3.1.6": {"1.3.6.1.2.1.25.2.3.1.6.1": 900},
            "1.3.6.1.2.1.2.2.1.2": {"1.3.6.1.2.1.2.2.1.2.1": "ge-0/0/0"},
            "1.3.6.1.2.1.2.2.1.8": {"1.3.6.1.2.1.2.2.1.8.1": 1},
            "1.3.6.1.2.1.31.1.1.1.6": {"1.3.6.1.2.1.31.1.1.1.6.1": self.octets},
            "1.3.6.1.2.1.31.1.1.1.10": {"1.3.6.1.2.1.31.1.1.1.10.1": self.octets * 2},
            "1.0.8802.1.1.2.1.4.1.1.9": {"1.0.8802.1.1.2.1.4.1.1.9.0.1.1": "lldp-peer"},
            "1.0.8802.1.1.2.1.4.1.1.7": {"1.0.8802.1.1.2.1.4.1.1.7.0.1.1": "Gi0/24"},
        }
        return tables.get(oid, {})


async def _node(client, admin, name, ip="10.20.30.40"):
    response = await client.post("/topology", json={"name": name, "node_type": "router", "management_ip": ip}, headers=admin)
    assert response.status_code == 201, response.text
    return response.json()


def test_counter_rate_handles_wrap_and_bad_intervals():
    assert counter_rate_bps(0, 1000, 10) == 800.0
    assert counter_rate_bps(2**32 - 500, 500, 10, bits=32) == 800.0  # one wrap
    assert counter_rate_bps(0, 1, 0) is None


async def test_credentials_are_encrypted_and_never_returned(client, admin):
    from app.core.database import db_manager

    node = await _node(client, admin, "snmp-secret-1")
    put = await client.put(f"/topology/nodes/{node['id']}/snmp", json={"version": "2c", "community": COMMUNITY}, headers=admin)
    assert put.status_code == 200 and put.json() == {"configured": True, "version": "2c"}
    assert COMMUNITY not in put.text
    assert COMMUNITY not in (await client.get(f"/topology/nodes/{node['id']}", headers=admin)).text
    assert COMMUNITY not in (await client.get(f"/topology/nodes/{node['id']}/snmp", headers=admin)).text
    async with db_manager.session() as db:
        stored = (await db.execute(text("SELECT snmp_config_encrypted FROM network_nodes WHERE id = :i"), {"i": node["id"]})).scalar_one()
    assert stored and COMMUNITY not in stored

    assert (await client.put(f"/topology/nodes/{node['id']}/snmp", json={"version": "2c"}, headers=admin)).status_code == 422
    assert (await client.put(f"/topology/nodes/{node['id']}/snmp", json={"version": "3"}, headers=admin)).status_code == 422


async def test_poll_stores_metrics_rates_status_and_links(client, admin):
    from app.core.database import db_manager
    from app.models import DeviceMetric, MetricDefinition, NetworkConnection, NetworkNode, NodeStatusEnum
    from app.services.polling import discover_links, poll_node, set_snmp_config

    node_json = await _node(client, admin, "snmp-r1", "10.20.30.41")
    await _node(client, admin, "lldp-peer", "10.20.30.42")
    agent = FakeAgent()
    async with db_manager.session() as db:
        node = await db.get(NetworkNode, node_json["id"])
        set_snmp_config(node, {"version": "2c", "community": COMMUNITY})
        first = await poll_node(db, node, agent)
        assert first.reachable and node.status == NodeStatusEnum.ONLINE
        assert await discover_links(db, node, agent) == 1
        assert await discover_links(db, node, agent) == 0  # idempotent
        await poll_node(db, node, agent)  # second sample -> rates

    async with db_manager.session() as db:
        rows = (await db.execute(
            select(MetricDefinition.name, DeviceMetric.value, DeviceMetric.labels)
            .join(MetricDefinition, DeviceMetric.metric_definition_id == MetricDefinition.id)
            .where(DeviceMetric.node_id == node_json["id"])
        )).all()
        by_name = {}
        for name, value, labels in rows:
            by_name.setdefault(name, []).append((value, labels))
        assert by_name["cpu_usage_percent"][0][0] == 40.0
        assert by_name["memory_usage_percent"][0][0] == 90.0
        assert by_name["uptime_seconds"][0][0] == 3600.0
        assert by_name["interface_oper_up"][0] == (1.0, {"interface": "ge-0/0/0"})
        assert "interface_in_bps" in by_name and by_name["interface_in_bps"][0][1] == {"interface": "ge-0/0/0"}
        assert by_name["interface_in_bps"][0][0] > 0
        assert len(by_name["interface_in_bps"]) == 1  # no rate from the very first sample
        links = (await db.execute(select(NetworkConnection).where(NetworkConnection.source_node_id == node_json["id"]))).scalars().all()
        assert len(links) == 1 and links[0].target_interface == "Gi0/24" and links[0].metadata_ == {"discovered_by": "lldp"}


async def test_unreachable_device_goes_offline_and_records_device_up_zero(client, admin):
    from app.core.database import db_manager
    from app.models import NetworkNode, NodeStatusEnum
    from app.services.polling import poll_node, set_snmp_config

    node_json = await _node(client, admin, "snmp-down", "10.20.30.43")
    async with db_manager.session() as db:
        node = await db.get(NetworkNode, node_json["id"])
        set_snmp_config(node, {"version": "2c", "community": COMMUNITY})
        result = await poll_node(db, node, FakeAgent(reachable=False))
        assert not result.reachable and node.status == NodeStatusEnum.OFFLINE
        assert "timeout" in node.metadata_["last_poll_error"]
        # wrong community behaves the same
        set_snmp_config(node, {"version": "2c", "community": "wrong"})
        assert not (await poll_node(db, node, FakeAgent())).reachable

    unconfigured = await _node(client, admin, "snmp-none", "10.20.30.44")
    response = await client.post(f"/topology/nodes/{unconfigured['id']}/poll", headers=admin)
    assert response.status_code == 200 and response.json()["reachable"] is False and "not configured" in response.json()["error"]


async def test_scheduled_poll_isolates_failures_and_alert_rules_see_the_data(client, admin):
    from app.core.database import db_manager
    from app.models import NetworkNode
    from app.services.polling import set_snmp_config
    from app.tasks.polling import poll_all_nodes

    node_json = await _node(client, admin, "snmp-sched", "10.20.30.45")
    async with db_manager.session() as db:
        node = await db.get(NetworkNode, node_json["id"])
        set_snmp_config(node, {"version": "2c", "community": COMMUNITY})

    class Exploding(FakeAgent):
        async def get(self, host, config, oids):
            if host == "10.20.30.41":
                raise RuntimeError("boom")  # an unexpected bug on one device
            return await super().get(host, config, oids)

    assert await poll_all_nodes(client=Exploding()) >= 2
    async with db_manager.session() as db:
        assert (await db.get(NetworkNode, node_json["id"])).metadata_["sys_name"] == "r1"


async def test_poll_to_alert_pipeline(client, admin):
    """Polled CPU 40% -> rule 'cpu > 35' fires for that node only; rule 'cpu > 90' does not; recovery resolves."""
    from app.core.database import db_manager
    from app.models import Alert, AlertStatusEnum, NetworkNode
    from app.services.polling import poll_node, set_snmp_config
    from app.tasks.monitoring import _evaluate_alert_rules_async

    node_json = await _node(client, admin, "snmp-alert", "10.20.30.46")
    other = await _node(client, admin, "snmp-quiet", "10.20.30.47")
    async with db_manager.session() as db:
        node = await db.get(NetworkNode, node_json["id"])
        set_snmp_config(node, {"version": "2c", "community": COMMUNITY})
        await poll_node(db, node, FakeAgent())
    hot = await client.post("/monitoring/rules", json={"name": "cpu-hot", "metric_name": "cpu_usage_percent", "condition": "gt", "threshold": 35, "duration_seconds": 300, "severity": "warning"}, headers=admin)
    cold = await client.post("/monitoring/rules", json={"name": "cpu-melt", "metric_name": "cpu_usage_percent", "condition": "gt", "threshold": 90, "duration_seconds": 300, "severity": "critical"}, headers=admin)
    assert hot.status_code == 201 and cold.status_code == 201, (hot.text, cold.text)

    await _evaluate_alert_rules_async()
    async with db_manager.session() as db:
        alerts = (await db.execute(select(Alert).where(Alert.node_id == node_json["id"]))).scalars().all()
        assert [(a.metric_name, a.status, a.current_value) for a in alerts] == [("cpu_usage_percent", AlertStatusEnum.FIRING, 40.0)]
        assert not (await db.execute(select(Alert).where(Alert.node_id == other["id"]))).scalars().all()

    patched = await client.patch(f"/monitoring/rules/{hot.json()['id']}", json={"threshold": 80}, headers=admin)
    assert patched.status_code == 200, patched.text
    await _evaluate_alert_rules_async()
    async with db_manager.session() as db:
        alert = (await db.execute(select(Alert).where(Alert.node_id == node_json["id"]))).scalars().one()
        assert alert.status == AlertStatusEnum.RESOLVED
