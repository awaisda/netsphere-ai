"""WebSocket events are filtered by the receiver's permissions (P0-10)."""
import json

import pytest

from tests.integration.test_api_flows import admin, client  # noqa: F401  (session fixtures)

pytestmark = pytest.mark.asyncio(loop_scope="session")


class FakeSocket:
    def __init__(self):
        self.received = []

    async def send_text(self, text):
        self.received.append(json.loads(text)["type"])


async def test_broadcast_only_reaches_clients_allowed_to_read_the_resource():
    from app.core.websocket import ConnectionManager

    manager = ConnectionManager()
    monitoring_only, everything, nothing = FakeSocket(), FakeSocket(), FakeSocket()
    await manager.register(monitoring_only, None, {"monitoring": ["read"]})
    await manager.register(everything, None, {"*": ["*"]})
    await manager.register(nothing, None, {})

    for event in ("alert.created", "security.alert.created", "diagnostic.completed", "mystery.event"):
        await manager.broadcast(event, {})

    assert monitoring_only.received == ["alert.created"]
    assert everything.received == ["alert.created", "security.alert.created", "diagnostic.completed", "mystery.event"]
    assert nothing.received == []  # unknown prefixes fail closed too


async def test_websocket_auth_loads_the_users_permissions(client, admin):
    from app.api.v1.realtime import _authenticate
    from tests.integration.test_api_flows import login

    await client.post("/auth/register", json={"email": "wsuser@example.com", "username": "wsuser", "password": "Viewer-Pass-123!"})
    viewer_token = (await login(client, "wsuser", "Viewer-Pass-123!"))["access_token"]
    _, viewer_permissions, _tenant = await _authenticate(viewer_token)
    assert "*" not in viewer_permissions.get("*", [])  # a viewer is not an admin
    assert await _authenticate("not-a-token") is None
