"""Regression tests for the approval safety model (P0-1 / P0-2).

The AI (chat or MCP) may only *propose* changes. An approval must come from a
different human, signed in interactively, who passed MFA within 15 minutes.
"""
import time

import pytest
from sqlalchemy import select

from tests.integration.helpers import create_mfa_approver
from tests.integration.test_api_flows import admin, client  # noqa: F401  (session fixtures)

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def _queue_action(client, admin_headers, node_name: str, source: str = "mcp"):
    """Queue a set_node_status proposal on behalf of the seeded admin (the proposer)."""
    from app.core.database import db_manager
    from app.models import User
    from app.services.ai_assistant import execute_tool

    created = await client.post("/topology", json={"name": node_name, "node_type": "router"}, headers=admin_headers)
    assert created.status_code == 201, created.text
    async with db_manager.session() as db:
        proposer = (await db.execute(select(User).where(User.username == "admin"))).scalars().one()
        queued = await execute_tool(db, proposer, "set_node_status", {"node": node_name, "status": "offline"}, source=source)
    assert queued["status"] == "pending_approval", queued
    return queued["action_id"], created.json()["id"]


async def _api_key(client, headers, name="mcp-client"):
    response = await client.post("/users/me/api-keys", json={"name": name, "scopes": ["*:*"]}, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()["key"]


async def test_mcp_key_cannot_approve(client, admin):
    """An MCP/API key, even one owned by a different MFA-enabled admin, gets 403."""
    action_id, node_id = await _queue_action(client, admin, "sec-node-key")
    approver_headers, _, _ = await create_mfa_approver(client, "sec-key-owner")
    key = await _api_key(client, approver_headers)

    response = await client.post(f"/ai/actions/{action_id}/approve", headers={"X-API-Key": key})
    assert response.status_code == 403
    assert response.json()["code"] == "HUMAN_SESSION_REQUIRED"
    rejected = await client.post(f"/ai/actions/{action_id}/reject", headers={"X-API-Key": key})
    assert rejected.status_code == 403

    node = (await client.get(f"/topology/nodes/{node_id}", headers=admin)).json()
    assert node["status"] != "offline", "an API key must never cause the change"


async def test_proposer_cannot_approve_own_action(client, admin):
    action_id, _ = await _queue_action(client, admin, "sec-node-self")
    # Give the proposer MFA and an otp session, then try to approve their own request.
    proposer_headers, _, _ = await create_mfa_approver(client, "admin", password="Admin-Test-Pass-123!")
    response = await client.post(f"/ai/actions/{action_id}/approve", headers=proposer_headers)
    assert response.status_code == 403
    assert response.json()["code"] == "SELF_APPROVAL_FORBIDDEN"
    await _disable_mfa("admin")


async def _disable_mfa(username):
    from app.core.database import db_manager
    from app.models import User

    async with db_manager.session() as db:
        user = (await db.execute(select(User).where(User.username == username))).scalars().one()
        user.mfa_enabled = False
        user.mfa_secret = None


async def test_session_without_mfa_or_with_stale_mfa_is_refused(client, admin):
    from app.core.database import db_manager
    from app.core.security import create_access_token
    from app.models import User

    action_id, _ = await _queue_action(client, admin, "sec-node-stale")
    approver_headers, approver_id, totp = await create_mfa_approver(client, "sec-stale-approver")

    async with db_manager.session() as db:
        approver = await db.get(User, approver_id)
        password_only = create_access_token(approver.id, amr=["pwd"])
        stale = create_access_token(approver.id, amr=["pwd", "otp"], auth_time=int(time.time()) - 16 * 60)

    for token in (password_only, stale):
        response = await client.post(f"/ai/actions/{action_id}/approve", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 403
        assert response.json()["code"] == "MFA_STEP_UP_REQUIRED"

    # Step-up turns the password-only session into an approval-capable one.
    stepped = await client.post("/auth/mfa/step-up", json={"code": totp.now()}, headers={"Authorization": f"Bearer {password_only}"})
    assert stepped.status_code == 200, stepped.text
    approved = await client.post(
        f"/ai/actions/{action_id}/approve", headers={"Authorization": f"Bearer {stepped.json()['access_token']}"}
    )
    assert approved.status_code == 200 and approved.json()["status"] == "approved"


async def test_user_without_mfa_cannot_approve(client, admin):
    action_id, _ = await _queue_action(client, admin, "sec-node-nomfa")
    from app.core.database import db_manager
    from app.core.security import get_password_hash
    from app.models import Role, User, UserRole

    async with db_manager.session() as db:
        user = User(email="nomfa@example.com", username="sec-nomfa", password_hash=get_password_hash("NoMfa-Pass-123!"), is_superuser=True)
        db.add(user)
        await db.flush()
        role = (await db.execute(select(Role).where(Role.name == "admin"))).scalars().one()
        db.add(UserRole(user_id=user.id, role_id=role.id))
    tokens = (await client.post("/auth/login", data={"username": "sec-nomfa", "password": "NoMfa-Pass-123!"})).json()
    response = await client.post(f"/ai/actions/{action_id}/approve", headers={"Authorization": f"Bearer {tokens['access_token']}"})
    assert response.status_code == 403 and response.json()["code"] == "MFA_NOT_ENABLED"


async def test_step_up_rejects_api_keys_and_bad_codes(client, admin):
    approver_headers, _, _ = await create_mfa_approver(client, "sec-stepup")
    key = await _api_key(client, approver_headers, "stepup-key")
    assert (await client.post("/auth/mfa/step-up", json={"code": "123456"}, headers={"X-API-Key": key})).status_code == 403
    assert (await client.post("/auth/mfa/step-up", json={"code": "000000"}, headers=approver_headers)).status_code == 401


async def test_automation_approval_requires_human_mfa_session(client, admin):
    job = (await client.post("/automation/jobs", json={"name": "sec-auto", "job_type": "report_generation", "requires_approval": True}, headers=admin)).json()
    run = (await client.post(f"/automation/jobs/{job['id']}/run", json={"dry_run": False}, headers=admin)).json()
    assert run["status"] == "waiting_approval"

    approver_headers, _, _ = await create_mfa_approver(client, "sec-auto-approver")
    key = await _api_key(client, approver_headers, "auto-key")
    by_key = await client.post(f"/automation/runs/{run['id']}/approve", headers={"X-API-Key": key})
    assert by_key.status_code == 403 and by_key.json()["code"] == "HUMAN_SESSION_REQUIRED"
    by_requester = await client.post(f"/automation/runs/{run['id']}/approve", headers=admin)
    assert by_requester.status_code == 403
    assert (await client.post(f"/automation/runs/{run['id']}/approve", headers=approver_headers)).status_code == 200
