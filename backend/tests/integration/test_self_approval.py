"""Org-level self-approval: off by default, chat-only, fresh MFA, audited."""
import pytest
from sqlalchemy import select

from tests.integration.helpers import create_mfa_approver
from tests.integration.test_api_flows import admin, client  # noqa: F401  (session fixtures)

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def _propose(client, headers, username, node, source):
    from app.core.database import db_manager
    from app.models import User
    from app.services.ai_assistant import execute_tool

    created = await client.post("/topology", json={"name": node, "node_type": "router"}, headers=headers)
    assert created.status_code == 201, created.text
    async with db_manager.session() as db:
        user = (await db.execute(select(User).where(User.username == username))).scalars().one()
        queued = await execute_tool(db, user, "set_node_status", {"node": node, "status": "offline"}, source=source)
    return queued["action_id"], created.json()["id"]


async def test_self_approval_is_off_by_default_then_opt_in_for_chat_only(client, admin):
    from app.core.database import db_manager
    from app.models import AuditLog

    owner, _, _ = await create_mfa_approver(client, "selfapp-owner")
    assert (await client.get("/ai/settings/self-approval", headers=owner)).json() == {"enabled": False}

    chat_id, chat_node = await _propose(client, owner, "selfapp-owner", "selfapp-chat-1", "chat")
    denied = await client.post(f"/ai/actions/{chat_id}/approve", headers=owner)
    assert denied.status_code == 403 and denied.json()["code"] == "SELF_APPROVAL_FORBIDDEN"

    # Only fresh-MFA platform admins can flip the switch.
    assert (await client.put("/ai/settings/self-approval", json={"enabled": True}, headers=admin)).status_code == 403  # no MFA session
    assert (await client.put("/ai/settings/self-approval", json={"enabled": True}, headers=owner)).json() == {"enabled": True}

    mcp_id, mcp_node = await _propose(client, owner, "selfapp-owner", "selfapp-mcp-1", "mcp")
    assert (await client.post(f"/ai/actions/{mcp_id}/approve", headers=owner)).status_code == 403  # MCP proposals never
    approved = await client.post(f"/ai/actions/{chat_id}/approve", headers=owner)
    assert approved.status_code == 200 and approved.json()["status"] == "approved", approved.text
    assert (await client.get(f"/topology/nodes/{chat_node}", headers=owner)).json()["status"] == "offline"
    assert (await client.get(f"/topology/nodes/{mcp_node}", headers=owner)).json()["status"] != "offline"

    async with db_manager.session() as db:
        flagged = (await db.execute(select(AuditLog).where(AuditLog.action == "ai.self_approved"))).scalars().all()
    assert len(flagged) == 1 and flagged[0].new_values["self_approved"] is True and str(flagged[0].resource_id) == chat_id

    # Switching it off restores four-eyes immediately.
    assert (await client.put("/ai/settings/self-approval", json={"enabled": False}, headers=owner)).json() == {"enabled": False}
    again_id, _ = await _propose(client, owner, "selfapp-owner", "selfapp-chat-2", "chat")
    assert (await client.post(f"/ai/actions/{again_id}/approve", headers=owner)).status_code == 403


async def test_tenant_users_and_non_admins_cannot_change_the_setting(client, admin):
    from tests.integration.test_tenancy import _tenant_user

    _, tenant_headers = await _tenant_user(client, admin, "selfapp-tenant")
    assert (await client.put("/ai/settings/self-approval", json={"enabled": True}, headers=tenant_headers)).status_code == 403
    assert (await client.get("/ai/settings/self-approval", headers=tenant_headers)).status_code == 403
