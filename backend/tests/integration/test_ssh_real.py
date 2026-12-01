"""The real asyncssh transport against an in-process SSH server: first verification of the SSH path."""
import asyncssh
import pytest

from app.services.config_backup import AsyncSshClient, BackupError, backup_node, get_ssh_config, set_ssh_config
from tests.integration.test_api_flows import admin, client  # noqa: F401  (session fixtures)
from tests.integration.test_config_backup import ROUTEROS_V1, SECRET

pytestmark = pytest.mark.asyncio(loop_scope="session")


class Router(asyncssh.SSHServer):
    def password_auth_supported(self):
        return True

    def validate_password(self, username, password):
        return username == "backup" and password == "right-pass"


async def start_router(host_key, output=ROUTEROS_V1, port=0):
    commands = []

    async def handle(process):
        commands.append(process.command)
        process.stdout.write(output)
        process.exit(0)

    server = await asyncssh.create_server(Router, "127.0.0.1", port, server_host_keys=[host_key], process_factory=handle)
    return server, server.sockets[0].getsockname()[1], commands


async def _node(client, admin, name, port, password="right-pass"):
    created = await client.post("/topology", json={"name": name, "node_type": "router", "vendor": "MikroTik", "management_ip": "127.0.0.1"}, headers=admin)
    node_id = created.json()["id"]
    put = await client.put(f"/topology/nodes/{node_id}/ssh", json={"username": "backup", "password": password, "port": port}, headers=admin)
    assert put.status_code == 200
    return node_id


async def test_backup_over_real_ssh_pins_the_host_key_and_refuses_a_different_one(client, admin):
    from app.core.database import db_manager
    from app.models import NetworkNode

    key_a, key_b = asyncssh.generate_private_key("ssh-ed25519"), asyncssh.generate_private_key("ssh-ed25519")
    server, port, commands = await start_router(key_a)
    try:
        node_id = await _node(client, admin, "ssh-real-1", port)
        async with db_manager.session() as db:
            node = await db.get(NetworkNode, node_id)
            first = await backup_node(db, node, AsyncSshClient(timeout=5))
            pinned = get_ssh_config(node)["host_key"]
        assert first["first"] and commands == ["/export"]  # read-only command, over a real SSH session
        assert pinned == key_a.export_public_key().decode().strip()
        async with db_manager.session() as db:
            content = (await client.get(f"/topology/configs/{first['snapshot_id']}", headers=admin)).json()["content"]
        assert SECRET in content and "by RouterOS" not in content

        async with db_manager.session() as db:  # same device again: same key, no change
            assert (await backup_node(db, await db.get(NetworkNode, node_id), AsyncSshClient(timeout=5)))["changed"] is False
    finally:
        server.close()
        await server.wait_closed()

    # An impostor on the same address/port with a different host key must be refused before any password is sent.
    impostor, _, impostor_commands = await start_router(key_b, port=port)
    try:
        async with db_manager.session() as db:
            with pytest.raises(BackupError, match="does not match the pinned key"):
                await backup_node(db, await db.get(NetworkNode, node_id), AsyncSshClient(timeout=5))
        assert impostor_commands == []

        # Legitimate replacement: unpin, the next backup pins the new key.
        assert (await client.delete(f"/topology/nodes/{node_id}/ssh/host-key", headers=admin)).status_code == 204
        async with db_manager.session() as db:
            node = await db.get(NetworkNode, node_id)
            await backup_node(db, node, AsyncSshClient(timeout=5))
            assert get_ssh_config(node)["host_key"] == key_b.export_public_key().decode().strip()
    finally:
        impostor.close()
        await impostor.wait_closed()


async def test_wrong_password_and_dead_port_fail_cleanly_without_leaking(client, admin):
    from app.core.database import db_manager
    from app.models import NetworkNode

    server, port, _ = await start_router(asyncssh.generate_private_key("ssh-ed25519"))
    try:
        node_id = await _node(client, admin, "ssh-real-2", port, password="WRONG-secret-pw")
        async with db_manager.session() as db:
            with pytest.raises(BackupError) as caught:
                await backup_node(db, await db.get(NetworkNode, node_id), AsyncSshClient(timeout=5))
        assert "WRONG-secret-pw" not in str(caught.value)
    finally:
        server.close()
        await server.wait_closed()
    dead = await _node(client, admin, "ssh-real-3", 1)  # nothing listens there
    async with db_manager.session() as db:
        with pytest.raises(BackupError, match="SSH failed"):
            await backup_node(db, await db.get(NetworkNode, dead), AsyncSshClient(timeout=3))


async def test_client_refuses_to_connect_without_a_pinned_key():
    with pytest.raises(BackupError, match="No pinned host key"):
        await AsyncSshClient().run("127.0.0.1", {"username": "u", "password": "p"}, "/export")


async def test_changing_the_login_keeps_the_pin(client, admin):
    from app.core.database import db_manager
    from app.models import NetworkNode

    node_id = await _node(client, admin, "ssh-real-4", 22)
    async with db_manager.session() as db:
        node = await db.get(NetworkNode, node_id)
        set_ssh_config(node, {**get_ssh_config(node), "host_key": "ssh-ed25519 AAAAFAKE"})
    await client.put(f"/topology/nodes/{node_id}/ssh", json={"username": "other", "password": "new-pass", "port": 22}, headers=admin)
    async with db_manager.session() as db:
        config = get_ssh_config(await db.get(NetworkNode, node_id))
    assert config["host_key"] == "ssh-ed25519 AAAAFAKE" and config["username"] == "other"
