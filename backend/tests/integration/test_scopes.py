"""API-key scope enforcement (P0-3): role permissions ∩ key scopes, everywhere."""
import json
import uuid

import pytest
from fastapi.routing import APIRoute
from sqlalchemy import select

from tests.integration.test_api_flows import admin, client  # noqa: F401  (session fixtures)

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def _key(client, headers, scopes, name=None):
    response = await client.post(
        "/users/me/api-keys", json={"name": name or f"k-{uuid.uuid4().hex[:6]}", "scopes": scopes}, headers=headers
    )
    assert response.status_code == 201, response.text
    return {"X-API-Key": response.json()["key"]}


async def test_scopes_are_required_and_validated(client, admin):
    assert (await client.post("/users/me/api-keys", json={"name": "noscope"}, headers=admin)).status_code == 422
    assert (await client.post("/users/me/api-keys", json={"name": "bad", "scopes": ["read"]}, headers=admin)).status_code == 422
    assert (await client.post("/users/me/api-keys", json={"name": "bad2", "scopes": ["nope:read"]}, headers=admin)).status_code == 422


async def test_read_scoped_key_reads_but_cannot_write(client, admin):
    ro = await _key(client, admin, ["*:read"])
    assert (await client.get("/topology", headers=ro)).status_code == 200
    denied = await client.post("/topology", json={"name": "ro-node", "node_type": "router"}, headers=ro)
    assert denied.status_code == 403 and denied.json()["code"] == "API_KEY_SCOPE_DENIED"
    # Superuser owner does not widen a narrow key.
    assert (await client.post("/users", json={"email": "x@example.com", "username": "x1", "password": "Xx-Pass-12345!"}, headers=ro)).status_code == 403


async def test_resource_scoped_key_is_limited_to_that_resource(client, admin):
    topo = await _key(client, admin, ["topology:write", "topology:read"])
    assert (await client.post("/topology", json={"name": "scoped-node", "node_type": "switch"}, headers=topo)).status_code == 201
    assert (await client.get("/ipam/networks", headers=topo)).status_code == 403
    assert (await client.post("/ipam/networks", json={"name": "n", "cidr": "10.250.0.0/16"}, headers=topo)).status_code == 403


async def test_legacy_key_without_scopes_is_read_only(client, admin):
    from app.core.database import db_manager
    from app.core.security import generate_api_key
    from app.models import APIKey, User

    key, key_hash, prefix = generate_api_key()
    async with db_manager.session() as db:
        owner = (await db.execute(select(User).where(User.username == "admin"))).scalars().one()
        db.add(APIKey(name="legacy", key_hash=key_hash, key_prefix=prefix, user_id=owner.id, scopes=[]))
    headers = {"X-API-Key": key}
    assert (await client.get("/topology", headers=headers)).status_code == 200
    assert (await client.post("/topology", json={"name": "legacy-node", "node_type": "router"}, headers=headers)).status_code == 403


def _authenticated_mutating_routes():
    import app.api.v1 as v1
    from app.api.deps import get_current_user_id

    def needs_auth(dependant):
        return any(d.call is get_current_user_id or needs_auth(d) for d in dependant.dependencies)

    routes = []
    for router_name in v1.__all__:
        for route in getattr(v1, router_name).routes:
            if isinstance(route, APIRoute) and needs_auth(route.dependant):
                for method in route.methods - {"GET", "HEAD", "OPTIONS"}:
                    routes.append((method, "/api/v1" + route.path))
    return sorted(routes)


async def test_read_key_is_denied_on_every_mutating_route(client, admin):
    """Parametrised over the live route table so new endpoints are covered automatically."""
    ro = await _key(client, admin, ["*:read"])
    routes = _authenticated_mutating_routes()
    assert len(routes) > 30
    failures = []
    for method, path in routes:
        url = path.replace("/api/v1", "")
        for name in ("node_id", "connection_id", "network_id", "subnet_id", "address_id", "rule_id", "alert_id",
                     "job_id", "run_id", "provider_id", "topology_id", "impairment_id", "conversation_id",
                     "action_id", "key_id", "user_id", "role_id", "session_id"):
            url = url.replace("{" + name + "}", str(uuid.uuid4()))
        response = await client.request(method, url, headers=ro, json={})
        if response.status_code != 403:
            failures.append((method, path, response.status_code))
    assert not failures, failures


async def test_mcp_and_ai_tools_respect_key_scopes(client, admin):
    from app.core.database import db_manager
    from app.core.permissions import load_permissions
    from app.models import User
    from app.services.ai_assistant import allowed_specs, execute_tool

    async with db_manager.session() as db:
        owner = (await db.execute(select(User).where(User.username == "admin"))).scalars().one()
        permissions = await load_permissions(db, owner, scopes=["*:read", "ai:write"])
        names = {spec.name for spec in allowed_specs(permissions)}
        assert "get_topology_summary" in names and "set_node_status" not in names and "run_diagnostic" not in names
        denied = await execute_tool(db, owner, "set_node_status", {"node": "x", "status": "offline"}, permissions=permissions)
        assert "Permission denied" in denied["error"]

    # Over HTTP: a read-only key's MCP tool list has no write tools.
    from httpx import ASGITransport, AsyncClient
    from app.main import app
    from tests.integration.helpers import fresh_mcp_session_manager

    session_manager = fresh_mcp_session_manager()
    ro = await _key(client, admin, ["*:read"])
    headers = {**ro, "Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
    async with session_manager.run():
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as raw:
            init = await raw.post("/mcp", headers=headers, json={
                "jsonrpc": "2.0", "id": 1, "method": "initialize",
                "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}},
            })
            call_headers = {**headers, "MCP-Protocol-Version": init.json()["result"]["protocolVersion"]}
            listed = await raw.post("/mcp", headers=call_headers, json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
            tool_names = [tool["name"] for tool in listed.json()["result"]["tools"]]
            assert "get_topology_summary" in tool_names
            assert not {"set_node_status", "acknowledge_alert", "run_diagnostic", "run_automation_job"} & set(tool_names)
            called = await raw.post("/mcp", headers=call_headers, json={
                "jsonrpc": "2.0", "id": 3, "method": "tools/call",
                "params": {"name": "set_node_status", "arguments": {"node": "x", "status": "offline"}},
            })
            assert called.json()["result"]["isError"] is True
            assert "Permission denied" in json.loads(called.json()["result"]["content"][0]["text"])["error"]
