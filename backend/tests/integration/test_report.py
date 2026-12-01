"""Service report: numbers, escaping, tenant scope."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from tests.integration.test_api_flows import admin, client  # noqa: F401  (session fixtures)

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def _device(client, headers, name, up_values, cpu):
    """Create a node with hourly rollups: up_values = list of 0/1 averages, cpu = constant."""
    from app.core.database import db_manager
    from app.models import MetricDefinition, MetricRollupHourly

    node = (await client.post("/topology", json={"name": name, "node_type": "router"}, headers=headers)).json()["id"]
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    async with db_manager.session() as db:
        defs = {}
        for metric in ("device_up", "cpu_usage_percent"):
            d = (await db.execute(select(MetricDefinition).where(MetricDefinition.name == metric))).scalars().first()
            if d is None:
                d = MetricDefinition(name=metric, metric_type="gauge")
                db.add(d)
                await db.flush()
            defs[metric] = d.id
        for i, up in enumerate(up_values):
            for metric, value in (("device_up", up), ("cpu_usage_percent", cpu)):
                db.add(MetricRollupHourly(node_id=node, metric_definition_id=defs[metric], interface="", bucket=now - timedelta(hours=i + 1),
                                          avg_value=value, min_value=value, max_value=value, samples=60))
    return node


async def test_report_numbers_and_html_escaping(client, admin):
    from app.core.database import db_manager
    from app.models import Alert, AlertSeverityEnum, AlertStatusEnum

    node = await _device(client, admin, "rep-<script>alert(1)</script>", [1.0, 1.0, 0.5, 0.5], cpu=77.0)
    now = datetime.now(timezone.utc)
    async with db_manager.session() as db:
        db.add(Alert(node_id=node, metric_name="device_up", severity=AlertSeverityEnum.CRITICAL, status=AlertStatusEnum.RESOLVED,
                     starts_at=now - timedelta(minutes=90), resolved_at=now - timedelta(minutes=30)))
    report = (await client.get("/monitoring/report", params={"days": 7}, headers=admin)).json()
    assert report["devices"]["total"] >= 1 and report["period"]["days"] == 7
    assert report["availability_percent"] is not None
    worst = next(d for d in report["least_available"] if d["name"].startswith("rep-"))
    assert worst["availability_percent"] == 75.0  # (1+1+.5+.5)/4
    assert any(d["name"].startswith("rep-") and d["avg_cpu_percent"] == 77.0 for d in report["busiest_cpu"])
    assert report["alerts"]["by_severity"]["critical"] >= 1 and report["alerts"]["mean_time_to_resolve_minutes"] is not None

    page = await client.get("/monitoring/report", params={"format": "html"}, headers=admin)
    assert page.headers["content-type"].startswith("text/html")
    assert "<script>alert(1)</script>" not in page.text and "&lt;script&gt;" in page.text  # device names are untrusted
    assert (await client.get("/monitoring/report", params={"days": 0}, headers=admin)).status_code == 422
    assert (await client.get("/monitoring/report", params={"format": "pdf"}, headers=admin)).status_code == 422


async def test_report_is_scoped_to_the_tenant(client, admin):
    from tests.integration.test_tenancy import _tenant_user

    _, user_a = await _tenant_user(client, admin, "repacme")
    _, user_b = await _tenant_user(client, admin, "repglobex")
    await _device(client, user_a, "rep-own-a", [1.0], cpu=10.0)
    await _device(client, user_b, "rep-own-b", [0.0], cpu=99.0)
    a = (await client.get("/monitoring/report", headers=user_a)).json()
    b = (await client.get("/monitoring/report", headers=user_b)).json()
    assert a["devices"]["total"] == 1 and a["availability_percent"] == 100.0 and a["busiest_cpu"][0]["name"] == "rep-own-a"
    assert b["devices"]["total"] == 1 and b["availability_percent"] == 0.0 and b["busiest_cpu"][0]["name"] == "rep-own-b"
    assert "rep-own-b" not in (await client.get("/monitoring/report", params={"format": "html"}, headers=user_a)).text


async def test_onboarding_checklist_reflects_real_state(client, admin):
    body = (await client.get("/monitoring/onboarding", headers=admin)).json()
    ids = [s["id"] for s in body["steps"]]
    assert ids == ["devices", "snmp", "data", "rules", "channel", "syslog", "logrules", "backup", "mfa"]
    assert body["total"] == 9 and body["done"] == sum(s["done"] for s in body["steps"])
    assert next(s for s in body["steps"] if s["id"] == "devices")["done"] is True  # earlier tests created nodes
    from tests.integration.test_tenancy import _tenant_user

    _, empty_tenant = await _tenant_user(client, admin, "onbtenant")
    mine = {s["id"]: s["done"] for s in (await client.get("/monitoring/onboarding", headers=empty_tenant)).json()["steps"]}
    assert mine["devices"] is False and mine["snmp"] is False and mine["backup"] is False  # a new customer starts from zero
