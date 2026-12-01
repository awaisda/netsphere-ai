"""Two tenants must be completely isolated; platform staff see both."""
import uuid
from datetime import datetime, timezone

import pytest

from tests.integration.test_api_flows import admin, bearer, client, login  # noqa: F401  (session fixtures)
from tests.integration.test_config_backup import ROUTEROS_V1, FakeSsh
from tests.integration.test_snmp_polling import COMMUNITY, FakeAgent

pytestmark = pytest.mark.asyncio(loop_scope="session")

PASSWORD = "Tenant-Pass-12345!"


async def _tenant_user(client, admin, tenant_name, role="tenant_admin"):
    tenant = await client.post("/users/tenants", json={"name": tenant_name}, headers=admin)
    assert tenant.status_code == 201, tenant.text
    tenant_id = tenant.json()["id"]
    username = f"{tenant_name}-user"
    created = await client.post("/users", json={"email": f"{username}@example.com", "username": username, "password": PASSWORD, "tenant_id": tenant_id}, headers=admin)
    assert created.status_code == 201 and created.json()["tenant_id"] == tenant_id, created.text
    roles = (await client.get("/users/roles/", headers=admin)).json()
    role_id = next(r["id"] for r in roles if r["name"] == role)
    await client.post(f"/users/{created.json()['id']}/roles", params={"role_id": role_id}, headers=admin)
    return tenant_id, bearer(await login(client, username, PASSWORD))


async def test_tenants_are_isolated_end_to_end(client, admin):
    from app.core.database import db_manager
    from app.models import Alert, AlertSeverityEnum, AlertStatusEnum, NetworkNode, SyslogEvent
    from app.services.config_backup import backup_node, set_ssh_config
    from app.services.polling import poll_node, set_snmp_config

    tag = uuid.uuid4().hex[:6]
    tenant_a, user_a = await _tenant_user(client, admin, f"acme{tag}")
    tenant_b, user_b = await _tenant_user(client, admin, f"globex{tag}")

    # Nodes are created by each tenant's own user and inherit the tenant.
    a1 = (await client.post("/topology", json={"name": f"a1-{tag}", "node_type": "router", "vendor": "MikroTik", "management_ip": "10.50.0.1"}, headers=user_a)).json()
    a2 = (await client.post("/topology", json={"name": f"a2-{tag}", "node_type": "switch"}, headers=user_a)).json()
    b1 = (await client.post("/topology", json={"name": f"b1-{tag}", "node_type": "router"}, headers=user_b)).json()
    staff_node = (await client.post("/topology", json={"name": f"staff-{tag}", "node_type": "server"}, headers=admin)).json()
    assert (await client.post("/topology/connections", json={"source_node_id": a1["id"], "target_node_id": a2["id"], "connection_type": "fiber"}, headers=user_a)).status_code == 201
    cross = await client.post("/topology/connections", json={"source_node_id": a1["id"], "target_node_id": b1["id"], "connection_type": "fiber"}, headers=user_a)
    assert cross.status_code == 404  # B's node does not exist for A

    async with db_manager.session() as db:  # data for A1 (collector context: no tenant -> sees everything)
        node = await db.get(NetworkNode, a1["id"])
        set_snmp_config(node, {"version": "2c", "community": COMMUNITY})
        set_ssh_config(node, {"username": "u", "password": "p"})
        await poll_node(db, node, FakeAgent())
        await backup_node(db, node, FakeSsh(ROUTEROS_V1))
        db.add(SyslogEvent(received_at=datetime.now(timezone.utc), source_ip="10.50.0.1", node_id=a1["id"], facility=1, severity=3, message="a1 secret message"))
        db.add(Alert(node_id=a1["id"], metric_name="cpu_usage_percent", severity=AlertSeverityEnum.WARNING, status=AlertStatusEnum.FIRING))
        db.add(Alert(node_id=b1["id"], metric_name="cpu_usage_percent", severity=AlertSeverityEnum.WARNING, status=AlertStatusEnum.FIRING))

    names = lambda response: {n["name"] for n in response.json()["nodes"]}  # noqa: E731
    assert names(await client.get("/topology", headers=user_a)) == {f"a1-{tag}", f"a2-{tag}"}
    assert names(await client.get("/topology", headers=user_b)) == {f"b1-{tag}"}
    assert {f"a1-{tag}", f"b1-{tag}", f"staff-{tag}"} <= names(await client.get("/topology", headers=admin))  # platform staff see all
    assert (await client.get("/topology/summary", headers=user_b)).json()["total_nodes"] == 1
    assert len((await client.get("/topology", headers=user_a)).json()["edges"]) == 1

    # Reading, changing and deleting another tenant's node behaves as if it does not exist.
    for method, url, body in (
        ("GET", f"/topology/nodes/{a1['id']}", None), ("PATCH", f"/topology/nodes/{a1['id']}", {"rack": "x"}),
        ("DELETE", f"/topology/nodes/{a1['id']}", None), ("PUT", f"/topology/nodes/{a1['id']}/snmp", {"version": "2c", "community": "x"}),
        ("POST", f"/topology/nodes/{a1['id']}/poll", None), ("POST", f"/topology/nodes/{a1['id']}/backup", None),
        ("GET", f"/topology/nodes/{a1['id']}/configs", None), ("GET", f"/monitoring/nodes/{a1['id']}/health", None),
    ):
        response = await client.request(method, url, headers=user_b, json=body)
        assert response.status_code == 404, (method, url, response.status_code)
    assert (await client.get(f"/topology/nodes/{a1['id']}", headers=admin)).json()["rack"] is None  # B's PATCH changed nothing
    assert (await client.get("/topology/path", params={"source": a1["id"], "target": b1["id"]}, headers=user_a)).status_code == 404

    # Metrics, syslog, configs, alerts, incidents.
    assert (await client.get("/monitoring/syslog", headers=user_a)).json()["total"] == 1
    assert (await client.get("/monitoring/syslog", headers=user_b)).json()["total"] == 0
    assert "a1 secret message" not in (await client.get("/monitoring/syslog", headers=user_b)).text
    assert len((await client.get(f"/topology/nodes/{a1['id']}/configs", headers=user_a)).json()["snapshots"]) == 1
    alerts_a = (await client.get("/monitoring/alerts", headers=user_a)).json()["items"]
    alerts_b = (await client.get("/monitoring/alerts", headers=user_b)).json()["items"]
    assert {a["node_id"] for a in alerts_a} == {a1["id"]} and {a["node_id"] for a in alerts_b} == {b1["id"]}
    from app.services.rollup import rollup_recent

    async with db_manager.session() as db:
        await rollup_recent(db)
    window = {"start": "2020-01-01T00:00:00Z", "end": "2100-01-01T00:00:00Z"}
    series_b = (await client.get("/monitoring/metrics", params=window, headers=user_b)).json()["results"]
    assert all(s["labels"]["node_id"] != a1["id"] for s in series_b)
    series_a = (await client.get("/monitoring/metrics", params=window, headers=user_a)).json()["results"]
    assert any(s["labels"]["node_id"] == a1["id"] for s in series_a)
    incident_nodes = {n["name"] for i in (await client.get("/monitoring/incidents", headers=user_b)).json()["incidents"] for n in i["nodes"]}
    assert incident_nodes == {f"b1-{tag}"}


async def test_ai_tools_are_tenant_scoped_and_modules_not_yet_tenant_aware_are_denied(client, admin):
    from app.core.database import db_manager
    from app.models import User
    from app.services.ai_assistant import execute_tool
    from app.core.permissions import load_permissions
    from app.core.tenancy import current_tenant_id
    from sqlalchemy import select

    tag = uuid.uuid4().hex[:6]
    _, user_a = await _tenant_user(client, admin, f"initech{tag}")
    _, user_b = await _tenant_user(client, admin, f"umbrella{tag}")
    await client.post("/topology", json={"name": f"ai-a-{tag}", "node_type": "router"}, headers=user_a)
    await client.post("/topology", json={"name": f"ai-b-{tag}", "node_type": "router"}, headers=user_b)

    conversation = (await client.post("/ai/conversations", json={"title": "t"}, headers=user_a)).json()
    reply = await client.post(f"/ai/conversations/{conversation['id']}/messages", json={"content": "show all routers and switches"}, headers=user_a)
    assert f"ai-a-{tag}" in reply.json()["content"] and f"ai-b-{tag}" not in reply.json()["content"]

    for url in ("/ipam/networks", "/security/alerts", "/cloud/providers", "/automation/jobs", "/audit/logs", "/users"):
        assert (await client.get(url, headers=user_a)).status_code == 403, url
    me = (await client.get("/users/me/permissions" if False else "/auth/me/permissions", headers=user_a)).json()
    assert set(me.get("permissions", me)) <= {"topology", "monitoring", "ai"}

    # Superuser flag cannot widen a tenant user.
    async with db_manager.session() as db:
        user = (await db.execute(select(User).where(User.username == f"initech{tag}-user"))).scalars().one()
        user.is_superuser = True
        assert "*" not in (await load_permissions(db, user))
        user.is_superuser = False
    current_tenant_id.set(None)


async def test_tenant_admin_endpoints_need_platform_staff(client, admin):
    tag = uuid.uuid4().hex[:6]
    _, tenant_user = await _tenant_user(client, admin, f"wayne{tag}")
    assert (await client.post("/users/tenants", json={"name": "x"}, headers=tenant_user)).status_code == 403
    assert (await client.get("/users/tenants", headers=tenant_user)).status_code == 403
    assert (await client.post("/users/tenants", json={"name": f"wayne{tag}"}, headers=admin)).status_code == 409
    bad = await client.post("/users", json={"email": "ghost@example.com", "username": "ghost1", "password": PASSWORD, "tenant_id": str(uuid.uuid4())}, headers=admin)
    assert bad.status_code == 422
    assert any(t["name"] == f"wayne{tag}" for t in (await client.get("/users/tenants", headers=admin)).json()["tenants"])


async def test_tenant_users_get_no_websocket_events():
    import json

    from app.core.websocket import ConnectionManager

    class Sock:
        def __init__(self):
            self.got = []

        async def send_text(self, text):
            self.got.append(json.loads(text)["type"])

    manager, staff, customer = ConnectionManager(), Sock(), Sock()
    await manager.register(staff, None, {"*": ["*"]}, None)
    await manager.register(customer, None, {"monitoring": ["read"]}, uuid.uuid4())
    await manager.broadcast("alert.created", {"node": "someone-elses"})
    assert staff.got == ["alert.created"] and customer.got == []
