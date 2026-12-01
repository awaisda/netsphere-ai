"""Local-mode (no LLM) assistant intents, and node health computed from polled SNMP metrics."""
import pytest

from tests.integration.test_api_flows import admin, client  # noqa: F401  (session fixtures)
from tests.integration.test_snmp_polling import COMMUNITY, FakeAgent, _node

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def _ask(client, admin, question):
    conversation = (await client.post("/ai/conversations", json={"title": "t"}, headers=admin)).json()
    reply = await client.post(f"/ai/conversations/{conversation['id']}/messages", json={"content": question}, headers=admin)
    assert reply.status_code == 200, reply.text
    return reply.json()["content"]


@pytest.mark.parametrize("question,expected", [
    ("show me firing alerts", "Get Active Alerts"),
    ("list subnets in ipam", "List Subnets"),
    ("what cloud resources do we have", "List Cloud Resources"),
    ("any automation jobs scheduled?", "List Automation Jobs"),
    ("show all routers and switches", "List Nodes"),
    ("give me an overview", "Get Topology Summary"),
    ("diagnose please", "Tell me an IP address"),
    ("security threats right now", "Get Security Alerts"),
])
async def test_local_mode_intents(client, admin, question, expected):
    assert expected in await _ask(client, admin, question)


async def test_health_uses_polled_metrics(client, admin):
    from app.core.database import db_manager
    from app.models import NetworkNode
    from app.services.polling import poll_node, set_snmp_config

    class Hot(FakeAgent):
        async def walk(self, host, config, oid):
            if oid == "1.3.6.1.2.1.25.3.3.1.2":
                return {"1.3.6.1.2.1.25.3.3.1.2.1": 97}
            return await super().walk(host, config, oid)

    created = await _node(client, admin, "health-hot", "10.20.30.60")
    async with db_manager.session() as db:
        node = await db.get(NetworkNode, created["id"])
        set_snmp_config(node, {"version": "2c", "community": COMMUNITY})
        await poll_node(db, node, Hot())

    answer = await _ask(client, admin, "health of health-hot")
    assert "health-hot" in answer and "CPU" in answer, answer


async def test_wildcards_typed_into_lookups_are_literal(client, admin):
    from app.core.database import db_manager
    from app.models import User
    from app.services.ai_assistant import execute_tool
    from sqlalchemy import select

    await _node(client, admin, "wild_card-1", "10.20.30.80")
    await _node(client, admin, "wildXcard-2", "10.20.30.81")
    async with db_manager.session() as db:
        user = (await db.execute(select(User).where(User.username == "admin"))).scalars().one()
        assert "No node matched" in (await execute_tool(db, user, "get_node", {"node": "%"}))["error"]
        listed = await execute_tool(db, user, "list_nodes", {"limit": 50})
        assert (await execute_tool(db, user, "get_node", {"node": "wild_card"}))["nodes"][0]["name"] == "wild_card-1"  # '_' is not a wildcard
    assert listed["nodes"]
