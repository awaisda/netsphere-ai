"""Notification channels (webhook/Slack), SSRF guard, delivery rules, maintenance windows."""
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import select, text

from app.services.alerting import UnsafeUrl, assert_safe_url
from tests.integration.test_api_flows import admin, bearer, client, login  # noqa: F401  (session fixtures)
from tests.integration.test_snmp_polling import COMMUNITY, FakeAgent, _node

pytestmark = pytest.mark.asyncio(loop_scope="session")

REAL_CLIENT = httpx.AsyncClient  # the monkeypatch below replaces httpx.AsyncClient
SLACK_URL = "https://93.184.216.34/services/T000/B000/SECRETTOKEN"
HOOK_URL = "https://93.184.216.35/hooks/abc"


class Recorder:
    """Stands in for httpx.AsyncClient; records posts and answers with scripted status codes."""

    def __init__(self, statuses=None):
        self.requests, self.statuses = [], list(statuses or [])

    def __call__(self, **kwargs):
        def handler(request: httpx.Request) -> httpx.Response:
            self.requests.append((str(request.url), json.loads(request.content)))
            code = self.statuses.pop(0) if self.statuses else 200
            if code == "boom":
                raise httpx.ConnectError("nope")
            return httpx.Response(code)

        return REAL_CLIENT(transport=httpx.MockTransport(handler), **kwargs)


async def test_ssrf_guard(monkeypatch):
    from app.core.config import settings

    for bad in ("http://127.0.0.1/x", "http://10.0.0.5/x", "http://192.168.1.1", "http://169.254.169.254/latest/meta-data",
                "http://[::1]/", "file:///etc/passwd", "ftp://93.184.216.34/", "https://", "not a url"):
        with pytest.raises(UnsafeUrl):
            await assert_safe_url(bad)
    await assert_safe_url("https://93.184.216.34/hook")  # public literal is fine
    monkeypatch.setattr(settings, "WEBHOOK_ALLOW_PRIVATE", True)
    await assert_safe_url("http://10.0.0.5/internal-mattermost")


async def test_channel_api_hides_and_encrypts_the_url(client, admin):
    from app.core.database import db_manager

    created = await client.post("/monitoring/channels", json={"name": "ops-slack", "kind": "slack", "url": SLACK_URL, "min_severity": "warning"}, headers=admin)
    assert created.status_code == 201, created.text
    assert "SECRETTOKEN" not in created.text and created.json()["host"] == "93.184.216.34"
    assert "SECRETTOKEN" not in (await client.get("/monitoring/channels", headers=admin)).text
    async with db_manager.session() as db:
        stored = (await db.execute(text("SELECT url_encrypted FROM notification_channels WHERE name='ops-slack'"))).scalar_one()
    assert "SECRETTOKEN" not in stored

    assert (await client.post("/monitoring/channels", json={"name": "ops-slack", "url": HOOK_URL}, headers=admin)).status_code == 409
    internal = await client.post("/monitoring/channels", json={"name": "evil", "url": "http://169.254.169.254/"}, headers=admin)
    assert internal.status_code == 422 and "public" in internal.text
    channel_id = created.json()["id"]
    assert (await client.patch(f"/monitoring/channels/{channel_id}", json={"min_severity": "critical", "is_enabled": False}, headers=admin)).json()["min_severity"] == "critical"
    assert (await client.patch(f"/monitoring/channels/{channel_id}", json={"url": "http://10.1.1.1/"}, headers=admin)).status_code == 422
    assert (await client.delete(f"/monitoring/channels/{channel_id}", headers=admin)).status_code == 204

    await client.post("/auth/register", json={"email": "chview@example.com", "username": "chviewer", "password": "Viewer-Pass-123!"})
    viewer = bearer(await login(client, "chviewer", "Viewer-Pass-123!"))
    assert (await client.get("/monitoring/channels", headers=viewer)).status_code == 403  # channel list reveals internal topology of alerting


async def _alert(db, node_id, severity, metric="cpu_usage_percent"):
    from app.models import Alert, AlertSeverityEnum, AlertStatusEnum
    from app.services.alerting import raise_alert

    alert = Alert(node_id=node_id, metric_name=metric, current_value=97.0, threshold=85.0, severity=AlertSeverityEnum(severity), status=AlertStatusEnum.FIRING)
    return alert, await raise_alert(db, alert)


async def test_delivery_respects_min_severity_formats_and_retries(client, admin, monkeypatch):
    from app.core.database import db_manager
    from app.models import NotificationChannel, NotificationLog
    from app.services.alerting import flush_new_alerts

    for name in ("sev-slack", "sev-hook"):
        await client.delete("/monitoring/channels/" + next((c["id"] for c in (await client.get("/monitoring/channels", headers=admin)).json()["channels"] if c["name"] == name), "x"), headers=admin)
    await client.post("/monitoring/channels", json={"name": "sev-slack", "kind": "slack", "url": SLACK_URL, "min_severity": "warning"}, headers=admin)
    await client.post("/monitoring/channels", json={"name": "sev-hook", "kind": "webhook", "url": HOOK_URL, "min_severity": "critical"}, headers=admin)
    # keep earlier tests' channels out of this assertion
    async with db_manager.session() as db:
        for channel in (await db.execute(select(NotificationChannel).where(NotificationChannel.name.notin_(["sev-slack", "sev-hook"])))).scalars():
            channel.is_enabled = False

    node = (await _node(client, admin, "notif-r1", "10.60.0.1"))["id"]
    recorder = Recorder([500, 500, 200])  # first delivery: two server errors, then success on the third try
    monkeypatch.setattr(httpx, "AsyncClient", recorder)
    async with db_manager.session() as db:
        await _alert(db, node, "warning")
        await _alert(db, node, "critical", "device_up")
        await db.commit()
        await flush_new_alerts(db)

    by_url = {}
    for url, body in recorder.requests:
        by_url.setdefault(url, []).append(body)
    assert len(by_url[SLACK_URL]) >= 2 and len(by_url[HOOK_URL]) == 1  # webhook only gets the critical alert
    slack_text = by_url[SLACK_URL][-1]["text"]
    assert "notif-r1" in slack_text and "CRITICAL" in slack_text or "WARNING" in slack_text
    hook = by_url[HOOK_URL][0]
    assert hook["event"] == "alert.firing" and hook["alert"]["node"] == "notif-r1" and hook["alert"]["severity"] == "critical"
    async with db_manager.session() as db:
        statuses = [r.status for r in (await db.execute(select(NotificationLog))).scalars()]
    assert statuses.count("sent") >= 2


async def test_failures_are_logged_without_leaking_the_url_and_4xx_is_not_retried(client, admin, monkeypatch):
    from app.core.database import db_manager
    from app.models import NotificationChannel, NotificationLog
    from app.services.alerting import notify_alert_ids

    async with db_manager.session() as db:
        for channel in (await db.execute(select(NotificationChannel))).scalars():
            channel.is_enabled = channel.name == "sev-hook"
    node = (await _node(client, admin, "notif-r2", "10.60.0.2"))["id"]
    recorder = Recorder([404])
    monkeypatch.setattr(httpx, "AsyncClient", recorder)
    async with db_manager.session() as db:
        alert, _ = await _alert(db, node, "critical", "memory_usage_percent")
        alert_id = alert.id
    assert await notify_alert_ids([alert_id]) == 0
    assert len(recorder.requests) == 1  # a 404 will not heal by retrying
    async with db_manager.session() as db:
        last = (await db.execute(select(NotificationLog).where(NotificationLog.alert_id == alert_id))).scalars().one()
    assert last.status == "failed" and last.error == "HTTP 404" and "hooks/abc" not in (last.error or "")

    recorder.statuses = ["boom", "boom", "boom"]  # network down: three tries, then give up quietly
    monkeypatch.setattr(httpx, "AsyncClient", recorder)
    assert await notify_alert_ids([alert_id]) == 0


async def test_test_endpoint_sends_a_labelled_message(client, admin, monkeypatch):
    recorder = Recorder()
    monkeypatch.setattr(httpx, "AsyncClient", recorder)
    channels = (await client.get("/monitoring/channels", headers=admin)).json()["channels"]
    hook = next(c for c in channels if c["name"] == "sev-hook")
    result = await client.post(f"/monitoring/channels/{hook['id']}/test", headers=admin)
    assert result.json() == {"ok": True, "error": None}
    assert recorder.requests[0][1]["event"] == "test"
    assert (await client.get("/monitoring/notifications/log", headers=admin)).status_code == 200


async def test_maintenance_windows_suppress_alerts(client, admin):
    from app.core.database import db_manager
    from app.services.alerting import in_maintenance

    node = (await _node(client, admin, "maint-r1", "10.60.0.3"))["id"]
    other = (await _node(client, admin, "maint-r2", "10.60.0.4"))["id"]
    now = datetime.now(timezone.utc)
    window = {"name": "firmware upgrade", "node_id": node, "starts_at": (now - timedelta(minutes=5)).isoformat(), "ends_at": (now + timedelta(hours=1)).isoformat()}
    created = await client.post("/monitoring/maintenance", json=window, headers=admin)
    assert created.status_code == 201, created.text
    assert (await client.post("/monitoring/maintenance", json={**window, "ends_at": window["starts_at"]}, headers=admin)).status_code == 422
    too_long = {**window, "ends_at": (now + timedelta(days=45)).isoformat()}
    assert (await client.post("/monitoring/maintenance", json=too_long, headers=admin)).status_code == 422
    assert (await client.post("/monitoring/maintenance", json={**window, "node_id": "00000000-0000-0000-0000-000000000000"}, headers=admin)).status_code == 404

    async with db_manager.session() as db:
        _, raised_here = await _alert(db, node, "critical")
        _, raised_elsewhere = await _alert(db, other, "critical")
        assert raised_here is False and raised_elsewhere is True  # only the node under maintenance is quiet
    assert any(w["name"] == "firmware upgrade" for w in (await client.get("/monitoring/maintenance", headers=admin)).json()["windows"])

    assert (await client.delete(f"/monitoring/maintenance/{created.json()['id']}", headers=admin)).status_code == 204
    async with db_manager.session() as db:
        assert not await in_maintenance(db, node)
        _, raised_now = await _alert(db, node, "critical", "memory_usage_percent")
        assert raised_now is True
        past = datetime.now(timezone.utc)
        assert not await in_maintenance(db, node, past + timedelta(days=2))  # windows expire on their own


async def test_rule_engine_end_to_end_with_notification_and_global_maintenance(client, admin, monkeypatch):
    from app.core.database import db_manager
    from app.models import NetworkNode, Alert, NotificationChannel
    from app.services.polling import poll_node, set_snmp_config
    from app.tasks.monitoring import _evaluate_alert_rules_async

    async with db_manager.session() as db:
        for channel in (await db.execute(select(NotificationChannel))).scalars():
            channel.is_enabled = channel.name == "sev-slack"
    node_id = (await _node(client, admin, "e2e-notify", "10.60.0.5"))["id"]
    async with db_manager.session() as db:
        node = await db.get(NetworkNode, node_id)
        set_snmp_config(node, {"version": "2c", "community": COMMUNITY})
        await poll_node(db, node, FakeAgent())  # cpu 40
    rule = await client.post("/monitoring/rules", json={"name": "e2e-cpu", "metric_name": "cpu_usage_percent", "condition": "gt", "threshold": 35, "duration_seconds": 600, "severity": "critical"}, headers=admin)
    assert rule.status_code == 201

    now = datetime.now(timezone.utc)
    global_window = await client.post("/monitoring/maintenance", json={"name": "all quiet", "starts_at": (now - timedelta(minutes=1)).isoformat(), "ends_at": (now + timedelta(minutes=30)).isoformat()}, headers=admin)
    recorder = Recorder()
    monkeypatch.setattr(httpx, "AsyncClient", recorder)
    await _evaluate_alert_rules_async()
    async with db_manager.session() as db:
        assert not (await db.execute(select(Alert).where(Alert.node_id == node_id))).scalars().all()
    assert recorder.requests == []  # suppressed: no alert, no notification

    await client.delete(f"/monitoring/maintenance/{global_window.json()['id']}", headers=admin)
    await _evaluate_alert_rules_async()
    async with db_manager.session() as db:
        assert len((await db.execute(select(Alert).where(Alert.node_id == node_id))).scalars().all()) == 1
    assert any(url == SLACK_URL and "e2e-notify" in body["text"] for url, body in recorder.requests)
