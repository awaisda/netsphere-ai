"""AI agent tools, approval queue, LLM tool loop (fake provider) and the MCP endpoint."""
import json
from datetime import datetime, timedelta, timezone

import pytest
from httpx import ASGITransport, AsyncClient

from tests.integration.test_api_flows import ADMIN, bearer, login  # noqa: F401  (fixtures below)
from tests.integration.test_api_flows import admin, client  # noqa: F401  re-export session fixtures

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def _viewer(client):
    await client.post("/auth/register", json={"email": "aiviewer@example.com", "username": "aiviewer", "password": "Viewer-Pass-123!"})
    return bearer(await login(client, "aiviewer", "Viewer-Pass-123!"))


async def _node(client, admin, name):
    response = await client.post("/topology", json={"name": name, "node_type": "switch"}, headers=admin)
    assert response.status_code == 201, response.text
    return response.json()


async def test_tools_respect_permissions():
    from app.core.database import db_manager
    from app.models import User
    from app.services.ai_assistant import allowed_specs, execute_tool
    from app.core.permissions import load_permissions
    from sqlalchemy import select

    async with db_manager.session() as db:
        viewer = (await db.execute(select(User).where(User.username == "viewer1"))).scalars().first()
        if viewer is None:
            pytest.skip("viewer1 is created by test_api_flows")
        permissions = await load_permissions(db, viewer)
        names = {spec.name for spec in allowed_specs(permissions)}
        assert "get_topology_summary" in names and "run_diagnostic" not in names and "set_node_status" not in names
        denied = await execute_tool(db, viewer, "list_subnets", {}, permissions=permissions)
        assert "Permission denied" in denied["error"]


async def test_action_is_queued_then_only_permitted_user_can_approve(client, admin):
    from app.core.database import db_manager
    from app.models import NetworkNode, User
    from app.services.ai_assistant import execute_tool
    from sqlalchemy import select

    node = await _node(client, admin, "agent-sw-1")
    async with db_manager.session() as db:
        user = (await db.execute(select(User).where(User.username == "admin"))).scalars().one()
        queued = await execute_tool(db, user, "set_node_status", {"node": "agent-sw-1", "status": "maintenance"})
        assert queued["status"] == "pending_approval"
        bad = await execute_tool(db, user, "set_node_status", {"node": "agent-sw-1", "status": "exploded"})
        assert "status must be one of" in bad["error"]
    action_id = queued["action_id"]

    # Nothing changed yet.
    assert (await client.get(f"/topology/nodes/{node['id']}", headers=admin)).json()["status"] == "unknown"

    viewer = await _viewer(client)
    forbidden = await client.post(f"/ai/actions/{action_id}/approve", headers=viewer)
    assert forbidden.status_code == 403
    assert all(a["id"] != action_id for a in (await client.get("/ai/actions", headers=viewer)).json())

    from tests.integration.helpers import create_mfa_approver

    approver, _, _ = await create_mfa_approver(client, "agent-approver")
    approved = await client.post(f"/ai/actions/{action_id}/approve", headers=approver)
    assert approved.status_code == 200 and approved.json()["status"] == "approved"
    assert (await client.get(f"/topology/nodes/{node['id']}", headers=admin)).json()["status"] == "maintenance"
    assert (await client.post(f"/ai/actions/{action_id}/approve", headers=approver)).status_code == 400

    async with db_manager.session() as db:
        stored = await db.get(NetworkNode, node["id"])
        assert stored.status.value == "maintenance"


async def test_expired_action_cannot_be_approved(client, admin):
    from app.core.database import db_manager
    from app.models import AIPendingAction, User
    from app.services.ai_assistant import execute_tool
    from sqlalchemy import select

    await _node(client, admin, "agent-sw-2")
    async with db_manager.session() as db:
        user = (await db.execute(select(User).where(User.username == "admin"))).scalars().one()
        queued = await execute_tool(db, user, "set_node_status", {"node": "agent-sw-2", "status": "offline"})
        action = await db.get(AIPendingAction, queued["action_id"])
        action.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    from tests.integration.helpers import create_mfa_approver

    approver, _, _ = await create_mfa_approver(client, "agent-approver")
    response = await client.post(f"/ai/actions/{queued['action_id']}/approve", headers=approver)
    assert response.status_code == 400 and "expired" in response.json()["detail"]


async def test_llm_tool_loop_queues_actions_and_reports(client, admin, monkeypatch):
    """Drive send_message with a scripted provider: tool call -> pending action -> final answer."""
    from app.services import ai_assistant
    from app.services.ai_assistant import LLMProvider, LLMResponse, LLMToolCall

    await _node(client, admin, "agent-sw-3")
    seen_tools = []

    class ScriptedProvider(LLMProvider):
        calls = 0

        async def complete(self, system, messages, tools):
            seen_tools.append({tool["name"] if "name" in tool else tool["function"]["name"] for tool in tools})
            ScriptedProvider.calls += 1
            if ScriptedProvider.calls == 1:
                return LLMResponse(
                    content="Checking first.",
                    tool_calls=[LLMToolCall(id="t1", name="set_node_status", arguments={"node": "agent-sw-3", "status": "maintenance"})],
                    model="scripted",
                )
            tool_result = json.loads(json.dumps(messages[-1]))
            assert "pending_approval" in json.dumps(tool_result)
            return LLMResponse(content="I queued maintenance for agent-sw-3; please approve it.", model="scripted")

    monkeypatch.setattr(ai_assistant, "get_llm_provider", lambda: ScriptedProvider())
    conversation = (await client.post("/ai/conversations", json={"title": "agent"}, headers=admin)).json()
    reply = await client.post(f"/ai/conversations/{conversation['id']}/messages", json={"content": "maintenance please"}, headers=admin)
    assert reply.status_code == 200, reply.text
    assert "approve" in reply.json()["content"]
    assert "set_node_status" in seen_tools[0]

    pending = (await client.get("/ai/actions", params={"conversation_id": conversation["id"]}, headers=admin)).json()
    assert len(pending) == 1 and pending[0]["source"] == "chat"
    rejected = await client.post(f"/ai/actions/{pending[0]['id']}/reject", json={"reason": "not now"}, headers=admin)
    assert rejected.json()["status"] == "rejected"
    messages = (await client.get(f"/ai/conversations/{conversation['id']}", headers=admin)).json()["messages"]
    assert any((m["content"] or "").startswith("Rejected:") for m in messages)


async def test_mcp_endpoint_lists_and_calls_tools(client):
    from app.main import app
    from tests.integration.helpers import fresh_mcp_session_manager

    session_manager = fresh_mcp_session_manager()

    tokens = await login(client, **ADMIN)
    headers = {
        "Authorization": f"Bearer {tokens['access_token']}",
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
    }
    async with session_manager.run():
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as raw:
            assert (await raw.post("/mcp", json={"jsonrpc": "2.0", "id": 0, "method": "tools/list"})).status_code == 401

            init = await raw.post("/mcp", headers=headers, json={
                "jsonrpc": "2.0", "id": 1, "method": "initialize",
                "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "pytest", "version": "1"}},
            })
            assert init.status_code == 200, init.text
            version = init.json()["result"]["protocolVersion"]
            call_headers = {**headers, "MCP-Protocol-Version": version}

            listed = await raw.post("/mcp", headers=call_headers, json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
            names = [tool["name"] for tool in listed.json()["result"]["tools"]]
            assert "get_topology_summary" in names and "set_node_status" in names

            called = await raw.post("/mcp", headers=call_headers, json={
                "jsonrpc": "2.0", "id": 3, "method": "tools/call",
                "params": {"name": "get_topology_summary", "arguments": {}},
            })
            result = called.json()["result"]
            assert result["isError"] is False and json.loads(result["content"][0]["text"])["total_nodes"] >= 1
