"""End-to-end API flows against a real PostgreSQL database (see tests/conftest.py)."""
import asyncio
import os
from urllib.parse import urlparse

import pyotp
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

pytestmark = pytest.mark.asyncio(loop_scope="session")

ADMIN = {"username": "admin", "password": "Admin-Test-Pass-123!"}


async def _ensure_database() -> None:
    import asyncpg

    url = urlparse(os.environ["TEST_DATABASE_URL"].replace("+asyncpg", ""))
    name = url.path.lstrip("/")
    admin_dsn = url._replace(path="/postgres").geturl()
    conn = await asyncpg.connect(admin_dsn, timeout=3)
    try:
        if not await conn.fetchval("SELECT 1 FROM pg_database WHERE datname = $1", name):
            await conn.execute(f'CREATE DATABASE "{name}"')
    finally:
        await conn.close()


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def client():
    try:
        await _ensure_database()
    except Exception as exc:  # no Postgres available
        pytest.skip(f"PostgreSQL not reachable for integration tests: {exc}")

    from app.core.database import db_manager
    from app.core.seed import seed_all
    from app.main import app

    await _settle_background_work()
    for attempt in range(5):  # a straggler holding a table lock can still deadlock DROP; wait and retry
        try:
            await db_manager.drop_all()
            break
        except Exception as exc:
            if "deadlock" not in str(exc).lower() or attempt == 4:
                raise
            await asyncio.sleep(0.5 * (attempt + 1))
    await db_manager.create_all()
    async with db_manager.session() as db:
        await seed_all(db)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test/api/v1") as http:
        yield http
    await _settle_background_work()
    await db_manager.close()


async def _settle_background_work():
    """Inline task fallbacks (automation runs, ...) may still be writing when the next module resets the schema."""
    from app.core.dispatch import _background_tasks

    pending = list(_background_tasks)
    if pending:
        await asyncio.gather(*pending, return_exceptions=True)


async def login(client, username, password):
    response = await client.post("/auth/login", data={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return response.json()


def bearer(tokens):
    return {"Authorization": f"Bearer {tokens['access_token']}"}


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def admin(client):
    return bearer(await login(client, **ADMIN))


async def test_refresh_works_with_multiple_sessions_and_logout_revokes(client):
    first = await login(client, **ADMIN)
    await login(client, **ADMIN)  # second session for the same user
    refreshed = await client.post("/auth/refresh", json={"refresh_token": first["refresh_token"]})
    assert refreshed.status_code == 200 and refreshed.json()["refresh_token"] != first["refresh_token"]  # rotated

    rotated = refreshed.json()
    out = await client.post("/auth/logout", json={"refresh_token": rotated["refresh_token"]}, headers={"Authorization": f"Bearer {rotated['access_token']}"})
    assert out.status_code == 200
    again = await client.post("/auth/refresh", json={"refresh_token": rotated["refresh_token"]})
    assert again.status_code == 401


async def test_malformed_token_is_401(client):
    response = await client.get("/auth/me", headers={"Authorization": "Bearer garbage"})
    assert response.status_code == 401


async def test_users_me_is_not_shadowed_and_viewer_permissions(client):
    created = await client.post(
        "/auth/register",
        json={"email": "viewer@example.com", "username": "viewer1", "password": "Viewer-Pass-123!"},
    )
    assert created.status_code == 201, created.text
    viewer = bearer(await login(client, "viewer1", "Viewer-Pass-123!"))

    me = await client.get("/users/me", headers=viewer)
    assert me.status_code == 200 and me.json()["username"] == "viewer1"

    perms = (await client.get("/auth/me/permissions", headers=viewer)).json()
    assert perms["roles"] == ["viewer"] and "topology" in perms["permissions"]

    forbidden = await client.post("/topology", json={"name": "x", "node_type": "router"}, headers=viewer)
    assert forbidden.status_code == 403


async def test_mfa_login_requires_second_factor(client):
    await client.post("/auth/register", json={"email": "mfa@example.com", "username": "mfauser", "password": "Mfa-User-Pass-123!"})
    tokens = await login(client, "mfauser", "Mfa-User-Pass-123!")
    enrol = (await client.post("/auth/mfa/enable", headers=bearer(tokens))).json()
    assert enrol["qr_code"].startswith("otpauth://")
    verify = await client.post("/auth/mfa/verify", json={"code": pyotp.TOTP(enrol["secret"]).now()}, headers=bearer(tokens))
    assert verify.status_code == 200

    challenge = await login(client, "mfauser", "Mfa-User-Pass-123!")
    assert challenge["mfa_required"] is True and challenge["access_token"] is None
    bad = await client.post("/auth/mfa/login", json={"mfa_token": challenge["mfa_token"], "code": "000000"})
    assert bad.status_code == 401
    backup = await client.post("/auth/mfa/login", json={"mfa_token": challenge["mfa_token"], "code": enrol["backup_codes"][0]})
    assert backup.status_code == 200 and backup.json()["access_token"]
    reused = await client.post("/auth/mfa/login", json={"mfa_token": challenge["mfa_token"], "code": enrol["backup_codes"][0]})
    assert reused.status_code == 401  # backup codes are single use


async def test_api_key_auth_and_expiry(client, admin):
    key = (await client.post("/users/me/api-keys", json={"name": "ci", "scopes": ["*:read"]}, headers=admin)).json()
    assert (await client.get("/auth/me", headers={"X-API-Key": key["key"]})).status_code == 200
    expired = (await client.post(
        "/users/me/api-keys", json={"name": "old", "scopes": ["*:read"], "expires_at": "2020-01-01T00:00:00Z"}, headers=admin
    )).json()
    assert (await client.get("/auth/me", headers={"X-API-Key": expired["key"]})).status_code == 401


async def test_topology_ipam_and_connectivity(client, admin):
    nodes = []
    for name, node_type, ip in [("r1", "router", "127.0.0.1"), ("s1", "switch", "10.9.0.2"), ("h1", "server", "127.0.0.1")]:
        response = await client.post(
            "/topology", json={"name": name, "node_type": node_type, "management_ip": ip, "metadata": {"rack": "A"}}, headers=admin
        )
        assert response.status_code == 201, response.text
        assert response.json()["management_ip"] == ip and response.json()["metadata"] == {"rack": "A"}
        nodes.append(response.json()["id"])
    for source, target in [(nodes[0], nodes[1]), (nodes[1], nodes[2])]:
        assert (await client.post("/topology/connections", json={"source_node_id": source, "target_node_id": target, "latency_ms": 1}, headers=admin)).status_code == 201

    connectivity = await client.post("/diagnostics/connectivity", json={"source": nodes[0], "target": nodes[2], "protocol": "tcp"}, headers=admin)
    assert connectivity.status_code == 200 and connectivity.json()["hops"] == 2

    network = await client.post("/ipam/networks", json={"name": "corp", "cidr": "10.50.0.0/16"}, headers=admin)
    assert network.status_code == 201
    subnet = await client.post("/ipam/subnets", json={"network_id": network.json()["id"], "name": "srv", "cidr": "10.50.1.0/24"}, headers=admin)
    assert subnet.status_code == 201
    listed = await client.get("/ipam/networks", headers=admin)
    assert listed.json()["items"][0]["cidr"] == "10.50.0.0/16"


async def _wait_for(client, path, headers, done=("completed", "failed", "cancelled"), timeout=20):
    for _ in range(int(timeout / 0.25)):
        body = (await client.get(path, headers=headers)).json()
        if body["status"] in done:
            return body
        await asyncio.sleep(0.25)
    raise AssertionError(f"{path} still {body['status']}")


async def test_diagnostic_run_executes_and_reports(client, admin):
    checks = (await client.get("/diagnostics/checks", headers=admin)).json()["checks"]
    dns = [check["id"] for check in checks if check["name"] == "dns_resolution"]
    run = await client.post("/diagnostics/runs", json={"name": "dns", "target_ip": "127.0.0.1", "check_ids": dns}, headers=admin)
    assert run.status_code == 201
    detail = await _wait_for(client, f"/diagnostics/runs/{run.json()['id']}", admin)
    assert detail["status"] == "completed" and detail["results"][0]["status"] == "pass"
    report = await client.get(f"/diagnostics/runs/{run.json()['id']}/report", headers=admin)
    assert report.status_code == 200


async def test_automation_approval_and_job_types(client, admin):
    job = (await client.post("/automation/jobs", json={"name": "validate", "job_type": "validation", "requires_approval": True}, headers=admin)).json()
    run = (await client.post(f"/automation/jobs/{job['id']}/run", json={"dry_run": False}, headers=admin)).json()
    assert run["status"] == "waiting_approval"
    # Requester can't approve their own run; a different MFA-verified admin can.
    assert (await client.post(f"/automation/runs/{run['id']}/approve", headers=admin)).status_code == 403
    from tests.integration.helpers import create_mfa_approver

    approver, _, _ = await create_mfa_approver(client, "flow-approver")
    assert (await client.post(f"/automation/runs/{run['id']}/approve", headers=approver)).status_code == 200
    finished = await _wait_for(client, f"/automation/runs/{run['id']}", admin)
    assert finished["status"] == "completed", finished
    assert finished["parameters"]["_result"]["findings"] is not None

    report_job = (await client.post("/automation/jobs", json={"name": "report", "job_type": "report_generation"}, headers=admin)).json()
    report_run = (await client.post(f"/automation/jobs/{report_job['id']}/run", json={"dry_run": True}, headers=admin)).json()
    assert (await _wait_for(client, f"/automation/runs/{report_run['id']}", admin))["status"] == "completed"


async def test_cloud_sync_and_simulation_lifecycle(client, admin):
    provider = (await client.post("/cloud/providers", json={"name": "sim", "provider_type": "aws", "is_simulated": True}, headers=admin)).json()
    sync = await client.post(f"/cloud/providers/{provider['id']}/sync", headers=admin)
    assert sync.status_code == 200 and sync.json()["total"] > 0
    resources = (await client.get(f"/cloud/providers/{provider['id']}/resources", headers=admin)).json()["resources"]
    assert len(resources) == sync.json()["total"]

    bad = await client.post("/simulation/topologies", json={"name": "bad", "topology_definition": {"nodes": [{"name": "a"}], "links": [{"source": "a", "target": "zz"}]}}, headers=admin)
    assert bad.status_code == 422
    topo = (await client.post("/simulation/topologies", json={"name": "lab", "topology_definition": {"nodes": [{"name": "h1"}, {"name": "h2"}], "links": [{"source": "h1", "target": "h2"}]}}, headers=admin)).json()
    deployed = (await client.post(f"/simulation/topologies/{topo['id']}/deploy", headers=admin)).json()
    assert deployed["status"] == "running"
    impairment = await client.post(f"/simulation/topologies/{topo['id']}/impairments", json={"type": "latency", "target": {"node": "h1"}, "parameters": {"latency_ms": 50}}, headers=admin)
    assert impairment.status_code == 201
    destroyed = (await client.delete(f"/simulation/topologies/{topo['id']}/destroy", headers=admin)).json()
    assert destroyed["status"] == "stopped"


async def test_ai_assistant_local_mode_uses_tools(client, admin):
    conversation = (await client.post("/ai/conversations", json={}, headers=admin)).json()
    reply = await client.post(f"/ai/conversations/{conversation['id']}/messages", json={"content": "Give me a topology summary"}, headers=admin)
    assert reply.status_code == 200
    body = reply.json()
    assert body["role"] == "assistant" and "placeholder" not in (body["content"] or "").lower()


async def test_metrics_exports_domain_series(client):
    from app.main import app

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as raw:
        text = (await raw.get("/metrics")).text
    assert "netsphere_node_status" in text and "netsphere_failed_logins_total" in text
