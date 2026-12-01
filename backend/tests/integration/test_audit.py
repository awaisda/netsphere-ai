"""Audit trail + append-only enforcement (P0-9)."""
import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from tests.integration.test_api_flows import admin, client  # noqa: F401  (session fixtures)

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def _rows(**filters):
    from app.core.database import db_manager
    from app.models import AuditLog

    async with db_manager.session() as db:
        query = select(AuditLog)
        for column, value in filters.items():
            query = query.where(getattr(AuditLog, column) == value)
        return (await db.execute(query.order_by(AuditLog.id))).scalars().all()


async def test_mutations_logins_and_ai_proposals_are_recorded(client, admin):
    from app.core.database import db_manager
    from app.models import User
    from app.services.ai_assistant import execute_tool

    created = await client.post("/topology", json={"name": "audited-sw", "node_type": "switch"}, headers=admin)
    node_id = created.json()["id"]
    await client.delete(f"/topology/nodes/{node_id}", headers=admin)
    await client.post("/auth/login", data={"username": "admin", "password": "wrong-password-xyz"})

    rows = await _rows()
    by_action = {}
    for row in rows:
        by_action.setdefault(row.action, []).append(row)
    assert "POST /topology" in by_action, sorted(by_action)
    assert any(r.status == "success" and r.user_id for r in by_action["POST /topology"])
    deleted = by_action["DELETE /topology/nodes/{node_id}"][-1]
    assert str(deleted.resource_id) == node_id and deleted.resource_type == "topology"
    failed = by_action["POST /auth/login"][-1]
    assert failed.status == "failed:401" and failed.user_id is None and failed.new_values == {"username": "admin"}
    assert "wrong-password-xyz" not in "".join(str(r.new_values) for r in rows)  # bodies/secrets never stored

    async with db_manager.session() as db:
        user = (await db.execute(select(User).where(User.username == "admin"))).scalars().one()
        await execute_tool(db, user, "set_node_status", {"node": "nowhere", "status": "offline"})
        queued = await execute_tool(db, user, "set_node_status", {"node": "audited-sw-2", "status": "offline"})
    if "action_id" in queued:
        proposed = await _rows(action="ai.action_proposed")
        assert proposed and proposed[-1].new_values["tool"] == "set_node_status"


async def test_audit_read_requires_permission(client, admin):
    await client.post("/auth/register", json={"email": "auditviewer@example.com", "username": "auditviewer", "password": "Viewer-Pass-123!"})
    from tests.integration.test_api_flows import bearer, login

    viewer = bearer(await login(client, "auditviewer", "Viewer-Pass-123!"))
    assert (await client.get("/audit/logs", headers=viewer)).status_code == 403
    assert (await client.get("/audit/logs", headers=admin)).status_code == 200


async def test_audit_log_is_append_only(client):
    from app.core.audit import APPEND_ONLY_SQL
    from app.core.database import db_manager
    from app.models import AuditLog

    async with db_manager.session() as db:  # same SQL as the migration
        for statement in APPEND_ONLY_SQL:
            await db.execute(text(statement))
        entry = AuditLog(action="test.append_only", status="success")
        db.add(entry)
        await db.flush()
        entry_id = entry.id

    for sql in (
        f"UPDATE audit_logs SET action = 'tampered' WHERE id = {entry_id}",
        f"DELETE FROM audit_logs WHERE id = {entry_id}",
        "TRUNCATE audit_logs",
    ):
        with pytest.raises(DBAPIError, match="append-only"):
            async with db_manager.session() as db:
                await db.execute(text(sql))

    # The retention job may delete, but only when it says so explicitly.
    async with db_manager.session() as db:
        await db.execute(text("SET LOCAL app.audit_retention = 'on'"))
        await db.execute(text(f"DELETE FROM audit_logs WHERE id = {entry_id}"))
    assert not await _rows(id=entry_id)
