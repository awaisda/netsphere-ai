"""Config backup: encrypted snapshots, change detection, diffs, permissions (Phase 2)."""
import pytest
from sqlalchemy import text

from app.services.config_backup import BackupError, driver_for, normalise
from tests.integration.test_api_flows import admin, bearer, client, login  # noqa: F401  (session fixtures)

pytestmark = pytest.mark.asyncio(loop_scope="session")

SECRET = "SuperSecretWifiKey123"
ROUTEROS_V1 = f"""# 2026-01-01 10:00:00 by RouterOS 7.14
# software id = ABCD-1234
/interface bridge add name=bridge1
/ip address add address=192.168.88.1/24 interface=bridge1
/interface wireless security-profiles set default wpa2-pre-shared-key={SECRET}
"""
ROUTEROS_V2 = ROUTEROS_V1.replace("2026-01-01 10:00:00", "2026-01-02 11:11:11") + "/ip dns set servers=1.1.1.1\n"


class FakeSsh:
    def __init__(self, output=ROUTEROS_V1, fail=False):
        self.output, self.fail, self.commands = output, fail, []

    async def run(self, host, config, command):
        self.commands.append(command)
        if self.fail:
            raise BackupError("SSH failed: TimeoutError")
        return self.output


async def _device(client, admin, name, ip, vendor="MikroTik"):
    created = await client.post("/topology", json={"name": name, "node_type": "router", "vendor": vendor, "management_ip": ip}, headers=admin)
    assert created.status_code == 201, created.text
    node_id = created.json()["id"]
    put = await client.put(f"/topology/nodes/{node_id}/ssh", json={"username": "backup", "password": "ssh-pass-xyz"}, headers=admin)
    assert put.status_code == 200
    return node_id


def test_drivers_and_normalisation():
    assert driver_for("MikroTik")[0] == "/export" and driver_for("Cisco Systems")[0] == "show running-config"
    assert driver_for("Netgear") is None and driver_for(None) is None
    assert "by RouterOS" not in normalise(ROUTEROS_V1, driver_for("mikrotik")[1])
    cisco = normalise("Building configuration...\nCurrent configuration : 1234 bytes\n! Last configuration change at 10:00\nhostname r1\n", driver_for("cisco")[1])
    assert cisco == "hostname r1\n"


async def test_ssh_credentials_are_write_only_and_validated(client, admin):
    from app.core.database import db_manager

    node_id = await _device(client, admin, "cfg-cred", "10.30.0.1")
    assert "ssh-pass-xyz" not in (await client.get(f"/topology/nodes/{node_id}", headers=admin)).text
    async with db_manager.session() as db:
        stored = (await db.execute(text("SELECT ssh_config_encrypted FROM network_nodes WHERE id=:i"), {"i": node_id})).scalar_one()
    assert stored and "ssh-pass-xyz" not in stored
    both = await client.put(f"/topology/nodes/{node_id}/ssh", json={"username": "u", "password": "p", "private_key": "k" * 30}, headers=admin)
    neither = await client.put(f"/topology/nodes/{node_id}/ssh", json={"username": "u"}, headers=admin)
    assert both.status_code == 422 and neither.status_code == 422


async def test_backup_dedupes_detects_change_encrypts_and_diffs(client, admin):
    from app.core.database import db_manager
    from app.models import NetworkNode
    from app.services.config_backup import backup_node

    node_id = await _device(client, admin, "cfg-mt1", "10.30.0.2")
    ssh = FakeSsh()
    async with db_manager.session() as db:
        node = await db.get(NetworkNode, node_id)
        first = await backup_node(db, node, ssh)
        same = await backup_node(db, node, FakeSsh(ROUTEROS_V1.replace("10:00:00", "23:59:59")))  # only the volatile header differs
        changed = await backup_node(db, node, FakeSsh(ROUTEROS_V2))
    assert first["first"] and not first["changed"]
    assert same == {"changed": False, "snapshot_id": first["snapshot_id"]}
    assert changed["changed"] and changed["snapshot_id"] != first["snapshot_id"]
    assert ssh.commands == ["/export"]  # read-only command only

    async with db_manager.session() as db:
        raw = (await db.execute(text("SELECT content_encrypted FROM config_snapshots WHERE node_id=:i"), {"i": node_id})).scalars().all()
    assert len(raw) == 2 and all(SECRET not in blob for blob in raw)  # encrypted at rest

    listing = (await client.get(f"/topology/nodes/{node_id}/configs", headers=admin)).json()["snapshots"]
    assert [s["id"] for s in listing] == [changed["snapshot_id"], first["snapshot_id"]]
    content = (await client.get(f"/topology/configs/{first['snapshot_id']}", headers=admin)).json()["content"]
    assert SECRET in content and "by RouterOS" not in content

    diff = (await client.get(f"/topology/nodes/{node_id}/configs/diff", headers=admin)).json()
    assert not diff["identical"] and "+/ip dns set servers=1.1.1.1" in diff["diff"]
    explicit = (await client.get(f"/topology/nodes/{node_id}/configs/diff", params={"from": first["snapshot_id"], "to": first["snapshot_id"]}, headers=admin)).json()
    assert explicit["identical"] is True
    assert (await client.get(f"/topology/nodes/{node_id}/configs/diff", params={"from": 0, "to": 1}, headers=admin)).status_code == 404


async def test_backup_failures_are_reported_not_stored(client, admin):
    from app.core.database import db_manager
    from app.models import NetworkNode
    from app.services.config_backup import backup_node

    unsupported = await _device(client, admin, "cfg-juniper", "10.30.0.3", vendor="Juniper")
    no_creds = (await client.post("/topology", json={"name": "cfg-nocred", "node_type": "router", "vendor": "Cisco", "management_ip": "10.30.0.4"}, headers=admin)).json()["id"]
    for node_id, expected in ((unsupported, "No backup driver"), (no_creds, "not configured")):
        response = await client.post(f"/topology/nodes/{node_id}/backup", headers=admin)
        assert response.status_code == 422 and expected in response.text, response.text

    node_id = await _device(client, admin, "cfg-down", "10.30.0.5", vendor="Cisco")
    async with db_manager.session() as db:
        node = await db.get(NetworkNode, node_id)
        with pytest.raises(BackupError):
            await backup_node(db, node, FakeSsh(fail=True))
        with pytest.raises(BackupError, match="empty"):
            await backup_node(db, node, FakeSsh(output="  \n"))
    assert (await client.get(f"/topology/nodes/{node_id}/configs", headers=admin)).json()["snapshots"] == []
    assert (await client.get(f"/topology/nodes/{node_id}/configs/diff", headers=admin)).status_code == 422  # <2 snapshots


async def test_scheduled_backup_isolates_failures_and_configs_need_write_permission(client, admin):
    from app.tasks.config_backup import backup_all

    await _device(client, admin, "cfg-sched", "10.30.0.6")

    class Flaky(FakeSsh):
        async def run(self, host, config, command):
            if host == "10.30.0.2":
                raise RuntimeError("unexpected bug")
            return await super().run(host, config, command)

    summary = await backup_all(Flaky(ROUTEROS_V2))
    assert summary["failed"] >= 1 and summary["changed"] >= 1

    await client.post("/auth/register", json={"email": "cfgviewer@example.com", "username": "cfgviewer", "password": "Viewer-Pass-123!"})
    viewer = bearer(await login(client, "cfgviewer", "Viewer-Pass-123!"))
    node_id = (await client.post("/topology", json={"name": "cfg-perm", "node_type": "router"}, headers=admin)).json()["id"]
    assert (await client.get(f"/topology/nodes/{node_id}/configs", headers=viewer)).status_code == 403
    assert (await client.get("/topology/configs/1", headers=viewer)).status_code == 403
    assert (await client.post(f"/topology/nodes/{node_id}/backup", headers=viewer)).status_code == 403


def test_more_vendor_drivers_pick_the_right_command_and_ignore_volatile_lines():
    cases = {
        "Juniper Networks": ("show configuration | display set", "## Last commit: 2026-01-01 10:00:00 UTC by admin\nset system host-name r1\n", "set system host-name r1\n"),
        "Arista": ("show running-config", "! Command: show running-config\n! Time: Tue Jan 1 10:00:00 2026\nhostname sw1\n", "hostname sw1\n"),
        "FortiGate-60F": ("show full-configuration", "#config-version=FGT60F-7.2-FW-build1:opmode=0:vdom=0\nconfig system global\nend\n", "config system global\nend\n"),
        "Huawei": ("display current-configuration", "!Software Version V200R010\n!Last configuration was updated at 10:00\nsysname r1\n", "sysname r1\n"),
    }
    for vendor, (command, raw, expected) in cases.items():
        driver = driver_for(vendor)
        assert driver is not None and driver[0] == command, vendor
        assert normalise(raw, driver[1]) == expected, vendor
