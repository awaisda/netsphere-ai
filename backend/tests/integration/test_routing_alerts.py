"""BGP/OSPF session state, per-series alert evaluation, starter alert rules."""
import pytest
from sqlalchemy import select

from app.services.snmp_collector import poll_device
from tests.integration.test_api_flows import admin, client  # noqa: F401  (session fixtures)
from tests.integration.test_snmp_polling import COMMUNITY, FakeAgent, _node
from tests.integration.test_vendor_profiles import Agent

pytestmark = pytest.mark.asyncio(loop_scope="session")

BGP = "1.3.6.1.2.1.15.3.1.2"
OSPF = "1.3.6.1.2.1.14.10.1.6"


async def test_bgp_and_ospf_state_become_per_peer_series():
    agent = Agent(tables={
        BGP: {f"{BGP}.192.0.2.1": 6, f"{BGP}.192.0.2.2": 3},  # established, active (down)
        OSPF: {f"{OSPF}.10.0.0.2.0": 8, f"{OSPF}.10.0.0.3.0": 2},  # full, init
    })
    series = {(n, tuple(l.items())): v for n, v, l in (await poll_device(agent, "h", {})).metrics if n in ("bgp_peer_up", "ospf_neighbor_full")}
    assert series == {
        ("bgp_peer_up", (("peer", "192.0.2.1"),)): 1.0, ("bgp_peer_up", (("peer", "192.0.2.2"),)): 0.0,
        ("ospf_neighbor_full", (("peer", "10.0.0.2"),)): 1.0, ("ospf_neighbor_full", (("peer", "10.0.0.3"),)): 0.0,
    }


class Peering(FakeAgent):
    def __init__(self, states):
        super().__init__()
        self.states = states

    async def walk(self, host, config, oid):
        if oid == BGP:
            return {f"{BGP}.{peer}": state for peer, state in self.states.items()}
        return await super().walk(host, config, oid)


async def test_each_bgp_peer_alerts_and_resolves_independently(client, admin):
    from app.core.database import db_manager
    from app.models import Alert, AlertStatusEnum, NetworkNode
    from app.services.polling import poll_node, set_snmp_config
    from app.tasks.monitoring import _evaluate_alert_rules_async

    node_id = (await _node(client, admin, "bgp-edge", "10.95.0.1"))["id"]
    rule = await client.post("/monitoring/rules", json={"name": "bgp-down", "metric_name": "bgp_peer_up", "condition": "lt", "threshold": 1, "duration_seconds": 600, "severity": "critical"}, headers=admin)
    assert rule.status_code == 201

    async def poll(states):
        async with db_manager.session() as db:
            node = await db.get(NetworkNode, node_id)
            set_snmp_config(node, {"version": "2c", "community": COMMUNITY})
            await poll_node(db, node, Peering(states))
        await _evaluate_alert_rules_async()

    async def firing():
        async with db_manager.session() as db:
            rows = (await db.execute(select(Alert).where(Alert.node_id == node_id, Alert.status == AlertStatusEnum.FIRING))).scalars().all()
        return {a.labels["peer"] for a in rows}

    await poll({"198.51.100.1": 6, "198.51.100.2": 3, "198.51.100.3": 1})  # two sessions down, one up
    assert await firing() == {"198.51.100.2", "198.51.100.3"}
    await poll({"198.51.100.1": 6, "198.51.100.2": 6, "198.51.100.3": 1})  # peer .2 recovers, .3 still down
    assert await firing() == {"198.51.100.3"}
    async with db_manager.session() as db:
        alert = (await db.execute(select(Alert).where(Alert.node_id == node_id, Alert.labels["peer"].astext == "198.51.100.3"))).scalars().one()
    assert alert.annotations["series"] == "peer=198.51.100.3"  # the alert says which session


async def test_starter_rules_seed_only_on_a_fresh_install(monkeypatch):
    from app.core import seed
    from app.core.config import settings
    from app.core.database import db_manager
    from app.models import AlertRule

    monkeypatch.setattr(settings, "SEED_DEFAULT_ALERT_RULES", True)
    async with db_manager.session() as db:
        existing = (await db.execute(select(AlertRule.id).limit(1))).first()
        await seed.seed_default_alert_rules(db)
        count = len((await db.execute(select(AlertRule.id))).all())
    assert existing is not None  # earlier tests created rules, so nothing is (re)added
    async with db_manager.session() as db:
        names = {r.name for r in (await db.execute(select(AlertRule))).scalars()}
    assert "BGP session down" not in names
    assert {rule[1] for rule in seed.DEFAULT_ALERT_RULES} >= {"device_up", "cpu_usage_percent", "bgp_peer_up", "ospf_neighbor_full"}
    assert count >= 1
