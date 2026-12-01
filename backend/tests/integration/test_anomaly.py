"""EWMA/z-score anomaly detection and its alert lifecycle."""
import random
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.services.anomaly import ewma_zscore
from tests.integration.test_api_flows import admin, client  # noqa: F401  (session fixtures)

pytestmark = pytest.mark.asyncio(loop_scope="session")


def _steady(n=60, base=30.0, jitter=1.0, seed=1):
    rng = random.Random(seed)
    return [base + rng.uniform(-jitter, jitter) for _ in range(n)]


def test_spike_is_anomalous_and_normal_values_are_not():
    assert ewma_zscore(_steady(10)) is None  # too little history
    spike = ewma_zscore(_steady() + [95.0])
    assert spike["z"] > 10 and abs(spike["mean"] - 30) < 2
    for value in (29.0, 31.5, 33.0):
        assert abs(ewma_zscore(_steady() + [value])["z"]) < 4
    drop = ewma_zscore(_steady(base=500, jitter=20) + [5.0])
    assert drop["z"] < -4  # sudden traffic loss counts too


def test_flat_series_ignores_tiny_wiggle_but_catches_a_real_jump():
    assert abs(ewma_zscore([10.0] * 40 + [10.4])["z"]) < 1
    assert ewma_zscore([10.0] * 40 + [40.0])["z"] > 4


async def test_scan_creates_one_alert_then_resolves_when_normal(client, admin):
    from app.core.database import db_manager
    from app.models import Alert, AlertStatusEnum, DeviceMetric, MetricDefinition
    from app.services.anomaly import scan_anomalies

    node = (await client.post("/topology", json={"name": "anom-1", "node_type": "router"}, headers=admin)).json()["id"]
    now = datetime.now(timezone.utc)
    async with db_manager.session() as db:
        definition = (await db.execute(select(MetricDefinition).where(MetricDefinition.name == "cpu_usage_percent"))).scalars().first()
        if definition is None:
            definition = MetricDefinition(name="cpu_usage_percent", metric_type="gauge")
            db.add(definition)
            await db.flush()
        values = _steady() + [96.0]
        for i, value in enumerate(values):
            db.add(DeviceMetric(node_id=node, metric_definition_id=definition.id, value=value, labels={}, recorded_at=now - timedelta(minutes=len(values) - i)))
    async with db_manager.session() as db:
        first = await scan_anomalies(db)
    async with db_manager.session() as db:
        again = await scan_anomalies(db)
        alerts = (await db.execute(select(Alert).where(Alert.node_id == node))).scalars().all()
    assert first["created"] == 1 and again["created"] == 0  # no duplicate while it persists
    assert len(alerts) == 1 and alerts[0].labels["source"] == "anomaly" and "usually about" in alerts[0].annotations["explanation"]

    async with db_manager.session() as db:  # back to normal: a newer sample resolves it
        db.add(DeviceMetric(node_id=node, metric_definition_id=alerts[0].rule_id or definition.id, value=30.0, labels={}, recorded_at=now + timedelta(minutes=1)))
        await db.flush()
        outcome = await scan_anomalies(db, now=now + timedelta(minutes=2))
        assert outcome["resolved"] == 1
        await db.flush()  # autoflush is off
        assert (await db.execute(select(Alert.status).where(Alert.node_id == node))).scalar_one() == AlertStatusEnum.RESOLVED
