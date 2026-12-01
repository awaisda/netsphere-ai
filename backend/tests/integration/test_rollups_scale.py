"""Hourly rollups, raw retention, sharded polling, topology paging, tenant-safe long-range queries."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select, text

from tests.integration.test_api_flows import admin, client  # noqa: F401  (session fixtures)
from tests.integration.test_snmp_polling import COMMUNITY, FakeAgent, _node

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def _seed_samples(client, admin, name, ip, samples):
    """samples: list of (hours_ago, value). Returns node id."""
    from app.core.database import db_manager
    from app.models import DeviceMetric, MetricDefinition

    node = (await _node(client, admin, name, ip))["id"]
    now = datetime.now(timezone.utc)
    async with db_manager.session() as db:
        definition = (await db.execute(select(MetricDefinition).where(MetricDefinition.name == "cpu_usage_percent"))).scalars().first()
        if definition is None:
            definition = MetricDefinition(name="cpu_usage_percent", metric_type="gauge")
            db.add(definition)
            await db.flush()
        for hours_ago, value in samples:
            db.add(DeviceMetric(node_id=node, metric_definition_id=definition.id, value=value, labels={}, recorded_at=now - timedelta(hours=hours_ago, minutes=1)))
    return node


async def test_rollup_summarises_is_idempotent_and_serves_long_ranges(client, admin):
    from app.core.database import db_manager
    from app.services.rollup import rollup_recent

    node = await _seed_samples(client, admin, "roll-1", "10.70.0.1", [(2, 10.0), (2, 30.0), (2, 20.0), (1, 50.0)])
    async with db_manager.session() as db:
        written = await rollup_recent(db, hours=5)
    assert written >= 2
    async with db_manager.session() as db:
        await rollup_recent(db, hours=5)  # again: upsert, no duplicates, same numbers
        rows = (await db.execute(text("SELECT avg_value, min_value, max_value, samples FROM metric_rollups_hourly WHERE node_id=:n ORDER BY bucket"), {"n": node})).all()
    assert [tuple(r) for r in rows] == [(20.0, 10.0, 30.0, 3), (50.0, 50.0, 50.0, 1)]

    window = {"start": (datetime.now(timezone.utc) - timedelta(days=30)).isoformat(), "end": datetime.now(timezone.utc).isoformat(), "node_ids": node, "metric_names": "cpu_usage_percent"}
    series = (await client.get("/monitoring/metrics", params=window, headers=admin)).json()["results"]
    assert series[0]["resolution"] == "1h" and [v for _, v in series[0]["values"]] == [20.0, 50.0]
    assert [v for _, v in series[0]["max"]] == [30.0, 50.0]


async def test_purge_keeps_rollups_and_removes_old_raw(client, admin):
    from app.core.database import db_manager
    from app.services.rollup import purge_raw

    node = await _seed_samples(client, admin, "roll-2", "10.70.0.2", [(24 * 10, 40.0), (24 * 10, 60.0), (1, 70.0)])
    async with db_manager.session() as db:
        removed = await purge_raw(db, keep_days=7)
        assert removed >= 2
    async with db_manager.session() as db:
        raw = (await db.execute(text("SELECT value FROM device_metrics WHERE node_id=:n"), {"n": node})).scalars().all()
        kept = (await db.execute(text("SELECT avg_value, samples FROM metric_rollups_hourly WHERE node_id=:n AND avg_value=50"), {"n": node})).all()
    assert raw == [70.0] and [tuple(k) for k in kept] == [(50.0, 2)]  # history survives as a summary


async def test_long_range_queries_stay_inside_the_tenant(client, admin):
    from app.core.database import db_manager
    from app.models import DeviceMetric, MetricDefinition
    from app.services.rollup import rollup_recent
    from tests.integration.test_tenancy import _tenant_user

    _, user_a = await _tenant_user(client, admin, "rollacme")
    _, user_b = await _tenant_user(client, admin, "rollglobex")
    a = (await client.post("/topology", json={"name": "roll-a", "node_type": "router"}, headers=user_a)).json()["id"]
    b = (await client.post("/topology", json={"name": "roll-b", "node_type": "router"}, headers=user_b)).json()["id"]
    async with db_manager.session() as db:
        definition = (await db.execute(select(MetricDefinition).where(MetricDefinition.name == "cpu_usage_percent"))).scalars().first()
        if definition is None:
            definition = MetricDefinition(name="cpu_usage_percent", metric_type="gauge")
            db.add(definition)
            await db.flush()
        for node in (a, b):
            db.add(DeviceMetric(node_id=node, metric_definition_id=definition.id, value=11.0, labels={}, recorded_at=datetime.now(timezone.utc) - timedelta(hours=1)))
    async with db_manager.session() as db:
        await rollup_recent(db)
    window = {"start": (datetime.now(timezone.utc) - timedelta(days=30)).isoformat(), "end": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()}
    seen_a = {s["labels"]["node_id"] for s in (await client.get("/monitoring/metrics", params=window, headers=user_a)).json()["results"]}
    seen_b = {s["labels"]["node_id"] for s in (await client.get("/monitoring/metrics", params=window, headers=user_b)).json()["results"]}
    assert seen_a == {a} and seen_b == {b}


async def test_polling_is_sharded_and_a_chunk_polls_only_its_devices(client, admin):
    from app.core.database import db_manager
    from app.models import NetworkNode
    from app.services.polling import set_snmp_config
    from app.tasks.polling import chunked, poll_all_nodes, pollable_node_ids

    assert chunked(list(range(5)), 2) == [[0, 1], [2, 3], [4]] and chunked([], 3) == []
    ids = []
    for i in range(3):
        node_id = (await _node(client, admin, f"shard-{i}", f"10.70.1.{i + 1}"))["id"]
        async with db_manager.session() as db:
            set_snmp_config(await db.get(NetworkNode, node_id), {"version": "2c", "community": COMMUNITY})
        ids.append(node_id)
    assert set(ids) <= set(await pollable_node_ids())
    assert await poll_all_nodes(client=FakeAgent(), node_ids=ids[:2]) == 2
    async with db_manager.session() as db:
        polled = [(await db.get(NetworkNode, i)).metadata_.get("sys_name") for i in ids]
    assert polled[0] and polled[1] and polled[2] is None  # the third was not in the chunk


async def test_topology_paging_for_large_estates(client, admin):
    for i in range(5):
        await _node(client, admin, f"page-{i}", f"10.70.2.{i + 1}")
    first = (await client.get("/topology", params={"limit": 2}, headers=admin)).json()["nodes"]
    second = (await client.get("/topology", params={"limit": 2, "offset": 2}, headers=admin)).json()["nodes"]
    assert len(first) == 2 and len(second) == 2 and not {n["id"] for n in first} & {n["id"] for n in second}
    assert [n["name"] for n in first] == sorted(n["name"] for n in first)
    assert (await client.get("/topology", params={"limit": 0}, headers=admin)).status_code == 422
