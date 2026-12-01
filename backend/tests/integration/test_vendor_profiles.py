"""Vendor SNMP fallbacks (Cisco, net-snmp), 32-bit counters, interface utilisation and error rates."""
import pytest
from sqlalchemy import select

from app.services.snmp_collector import SnmpError, counter_rate, poll_device
from tests.integration.test_api_flows import admin, client  # noqa: F401  (session fixtures)
from tests.integration.test_snmp_polling import COMMUNITY, _node

pytestmark = pytest.mark.asyncio(loop_scope="session")

IF = "1.3.6.1.2.1.2.2.1"
HC = "1.3.6.1.2.1.31.1.1.1"


class Agent:
    """Tiny scriptable agent: tables maps a walked OID to {oid: value}; scalars maps a get OID to a value."""

    def __init__(self, tables=None, scalars=None):
        self.tables, self.scalars = tables or {}, scalars or {}

    async def get(self, host, config, oids):
        if "1.3.6.1.2.1.1.5.0" in oids:
            return {"1.3.6.1.2.1.1.1.0": "x", "1.3.6.1.2.1.1.3.0": 100, "1.3.6.1.2.1.1.5.0": "x"}
        return {oid: self.scalars[oid] for oid in oids if oid in self.scalars}

    async def walk(self, host, config, oid):
        return self.tables.get(oid, {})


def test_counter_rate_semantics():
    assert counter_rate(100, 300, 10) == 20.0
    assert counter_rate(2**32 - 10, 90, 10, bits=32) == 10.0  # 32-bit wrap is normal
    assert counter_rate(500, 100, 10, bits=64) is None  # a 64-bit counter going backwards = device restart: no wild spike
    assert counter_rate(1, 2, 0) is None


async def test_cisco_profile_supplies_cpu_and_memory():
    agent = Agent(tables={
        "1.3.6.1.4.1.9.9.109.1.1.1.1.7": {"1.3.6.1.4.1.9.9.109.1.1.1.1.7.1": 41, "1.3.6.1.4.1.9.9.109.1.1.1.1.7.2": 43},
        "1.3.6.1.4.1.9.9.48.1.1.1.5": {"1.3.6.1.4.1.9.9.48.1.1.1.5.1": 300},
        "1.3.6.1.4.1.9.9.48.1.1.1.6": {"1.3.6.1.4.1.9.9.48.1.1.1.6.1": 700},
    })
    result = await poll_device(agent, "10.0.0.1", {})
    values = {name: value for name, value, _ in result.metrics}
    assert values["cpu_usage_percent"] == 42.0 and values["memory_usage_percent"] == 30.0


async def test_net_snmp_profile_and_junk_values_are_ignored():
    agent = Agent(scalars={"1.3.6.1.4.1.2021.11.11.0": 80, "1.3.6.1.4.1.2021.4.5.0": 1000, "1.3.6.1.4.1.2021.4.6.0": 250})
    values = {name: value for name, value, _ in (await poll_device(agent, "h", {})).metrics}
    assert values["cpu_usage_percent"] == 20.0 and values["memory_usage_percent"] == 75.0
    junk = Agent(scalars={"1.3.6.1.4.1.2021.11.11.0": "No Such Object currently exists at this OID"})
    assert "cpu_usage_percent" not in {n for n, _, _ in (await poll_device(junk, "h", {})).metrics}


async def test_generic_mib_wins_over_vendor_fallbacks():
    agent = Agent(tables={"1.3.6.1.2.1.25.3.3.1.2": {"1.3.6.1.2.1.25.3.3.1.2.1": 10},
                          "1.3.6.1.4.1.9.9.109.1.1.1.1.7": {"x.1": 99}})
    assert {n: v for n, v, _ in (await poll_device(agent, "h", {})).metrics}["cpu_usage_percent"] == 10.0


async def test_32bit_counters_are_flagged_and_speed_errors_collected():
    agent = Agent(tables={
        f"{IF}.2": {f"{IF}.2.1": "Gi0/1"}, f"{IF}.8": {f"{IF}.8.1": 1},
        f"{IF}.10": {f"{IF}.10.1": 5000}, f"{IF}.16": {f"{IF}.16.1": 7000},  # no HC counters on this device
        f"{IF}.14": {f"{IF}.14.1": 3}, f"{IF}.20": {f"{IF}.20.1": 1},
        f"{HC}.15": {f"{HC}.15.1": 1000},
    })
    names = {n for n, _, _ in (await poll_device(agent, "h", {})).metrics}
    assert {"interface_in_octets_32", "interface_out_octets_32", "interface_in_errors", "interface_out_errors", "interface_speed_mbps"} <= names
    assert "interface_in_octets" not in names


class Link(Agent):
    """One gigabit interface whose counters move between polls."""

    def __init__(self, in_octets, out_octets, in_err, out_err, hc=True):
        super().__init__()
        base, speed = (HC, f"{HC}.15"), None
        in_oid, out_oid = (f"{HC}.6", f"{HC}.10") if hc else (f"{IF}.10", f"{IF}.16")
        self.tables = {
            f"{IF}.2": {f"{IF}.2.1": "ether1"}, f"{IF}.8": {f"{IF}.8.1": 1},
            in_oid: {f"{in_oid}.1": in_octets}, out_oid: {f"{out_oid}.1": out_octets},
            f"{IF}.14": {f"{IF}.14.1": in_err}, f"{IF}.20": {f"{IF}.20.1": out_err}, f"{HC}.15": {f"{HC}.15.1": 1000},
        }


async def test_utilisation_percent_and_error_rate_are_stored(client, admin):
    from app.core.database import db_manager
    from app.models import DeviceMetric, MetricDefinition, NetworkNode
    from app.services.polling import poll_node, set_snmp_config

    node_id = (await _node(client, admin, "vendor-util", "10.80.0.1"))["id"]
    async with db_manager.session() as db:
        node = await db.get(NetworkNode, node_id)
        set_snmp_config(node, {"version": "2c", "community": COMMUNITY})
        await poll_node(db, node, Link(0, 0, 0, 0))
        # pretend the first sample was taken exactly 10 s ago
        counters = {k: [v[0], v[1] - 10] for k, v in node.metadata_["counters"].items()}
        node.metadata_ = {**node.metadata_, "counters": counters}
        # in: 250 Mbit/s over 10 s on a 1 Gbit/s link; out: 500 Mbit/s; 30 + 20 errors over 10 s
        await poll_node(db, node, Link(312_500_000, 625_000_000, 30, 20))
    async with db_manager.session() as db:
        rows = (await db.execute(
            select(MetricDefinition.name, DeviceMetric.value).join(MetricDefinition, DeviceMetric.metric_definition_id == MetricDefinition.id)
            .where(DeviceMetric.node_id == node_id)
        )).all()
    got = {}
    for name, value in rows:
        got.setdefault(name, []).append(value)
    assert got["interface_in_bps"][0] == pytest.approx(250_000_000, rel=0.01) and got["interface_out_bps"][0] == pytest.approx(500_000_000, rel=0.01)
    assert got["interface_in_util_percent"][0] == pytest.approx(25.0, rel=0.01) and got["interface_out_util_percent"][0] == pytest.approx(50.0, rel=0.01)
    assert got["interface_errors_per_sec"][0] == pytest.approx(5.0, rel=0.01)  # in + out errors combined
    assert "interface_speed_mbps" not in got  # configuration, not a time series


async def test_device_restart_does_not_create_a_traffic_spike(client, admin):
    from app.core.database import db_manager
    from app.models import DeviceMetric, MetricDefinition, NetworkNode
    from app.services.polling import poll_node, set_snmp_config

    node_id = (await _node(client, admin, "vendor-reset", "10.80.0.2"))["id"]
    async with db_manager.session() as db:
        node = await db.get(NetworkNode, node_id)
        set_snmp_config(node, {"version": "2c", "community": COMMUNITY})
        await poll_node(db, node, Link(9_000_000_000, 9_000_000_000, 0, 0))
        node.metadata_ = {**node.metadata_, "counters": {k: [v[0], v[1] - 60] for k, v in node.metadata_["counters"].items()}}
        await poll_node(db, node, Link(1000, 1000, 0, 0))  # counters restarted from ~0
    async with db_manager.session() as db:
        names = {n for (n,) in (await db.execute(
            select(MetricDefinition.name).join(DeviceMetric, DeviceMetric.metric_definition_id == MetricDefinition.id).where(DeviceMetric.node_id == node_id)
        )).all()}
    assert "interface_in_bps" not in names  # no rate rather than a nonsense value
