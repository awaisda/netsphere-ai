"""Device configuration backup over SSH: MikroTik RouterOS, Cisco IOS, Juniper, Arista, Fortinet, Huawei.

Snapshots are stored Fernet-encrypted (configs hold secrets), de-duplicated by hash of the
*normalised* text (volatile header lines removed), and diffed with difflib.
Nothing here ever writes to a device: commands are read-only (`/export`, `show running-config`).
"""
from __future__ import annotations

import difflib
import hashlib
import json
import logging
import re
from typing import Any, Dict, Optional, Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import decrypt, encrypt
from app.models import ConfigSnapshot, NetworkNode

logger = logging.getLogger(__name__)

MAX_CONFIG_BYTES = 2_000_000


class BackupError(Exception):
    pass


class SshClient(Protocol):
    async def run(self, host: str, config: Dict[str, Any], command: str) -> str: ...


# vendor keyword (case-insensitive substring of node.vendor) -> (read-only command, volatile-line patterns)
DRIVERS = {
    "mikrotik": ("/export", [r"^#\s.*by RouterOS.*$", r"^#\s+software id\s*=.*$", r"^#\s+serial number\s*=.*$"]),
    "cisco": ("show running-config", [r"^Building configuration.*$", r"^Current configuration\s*:.*$",
                                       r"^!\s*Last configuration change.*$", r"^!\s*NVRAM config last updated.*$",
                                       r"^ntp clock-period.*$"]),
    # Added later; commands are the vendors' documented read-only ones, NOT VERIFIED on real devices.
    "juniper": ("show configuration | display set", [r"^##\s*Last (commit|changed):.*$"]),
    "arista": ("show running-config", [r"^!\s*(Command|Time):.*$"]),
    "fortinet": ("show full-configuration", [r"^#(config-version|conf_file_ver)=.*$"]),
    "fortigate": ("show full-configuration", [r"^#(config-version|conf_file_ver)=.*$"]),
    "huawei": ("display current-configuration", [r"^!(Software Version|Last configuration was (updated|saved)).*$"]),
}


def driver_for(vendor: Optional[str]):
    name = (vendor or "").lower()
    for key, driver in DRIVERS.items():
        if key in name:
            return driver
    return None


def normalise(text: str, patterns) -> str:
    compiled = [re.compile(p, re.I) for p in patterns]
    lines = [line.rstrip() for line in text.replace("\r\n", "\n").split("\n")]
    return "\n".join(line for line in lines if not any(p.match(line) for p in compiled)).strip() + "\n"


def set_ssh_config(node: NetworkNode, config: Dict[str, Any]) -> None:
    node.ssh_config_encrypted = encrypt(json.dumps(config))


def get_ssh_config(node: NetworkNode) -> Optional[Dict[str, Any]]:
    return json.loads(decrypt(node.ssh_config_encrypted)) if node.ssh_config_encrypted else None


class AsyncSshClient:
    """Real transport (asyncssh), verified against an in-process SSH server in tests; NOT VERIFIED on real routers.

    Host keys are pinned per node (trust on first use): the first backup stores the device's key inside the
    encrypted SSH settings, every later connection must present exactly that key *before* any credential is sent.
    """

    def __init__(self, timeout: float = 20.0):
        self.timeout = timeout

    async def fetch_host_key(self, host: str, config: Dict[str, Any]) -> str:
        import asyncssh

        import asyncio

        try:
            key = await asyncio.wait_for(asyncssh.get_server_host_key(host, port=int(config.get("port", 22))), self.timeout)
        except (OSError, asyncssh.Error, asyncio.TimeoutError) as exc:
            raise BackupError(f"SSH failed: {type(exc).__name__}") from exc
        if key is None:
            raise BackupError("SSH failed: the device did not present a host key")
        return key.export_public_key().decode().strip()

    async def run(self, host: str, config: Dict[str, Any], command: str) -> str:
        import asyncssh

        if not config.get("host_key"):
            raise BackupError("No pinned host key; refusing to connect without verifying the device")
        options = {
            "username": config["username"], "port": int(config.get("port", 22)), "connect_timeout": self.timeout,
            "known_hosts": ([asyncssh.import_public_key(config["host_key"])], [], []),
        }
        if config.get("private_key"):
            options["client_keys"] = [asyncssh.import_private_key(config["private_key"])]
        else:
            options["password"] = config.get("password")
        try:
            async with asyncssh.connect(host, **options) as connection:
                result = await connection.run(command, check=False, timeout=self.timeout)
        except asyncssh.HostKeyNotVerifiable as exc:
            raise BackupError("The device's SSH host key does not match the pinned key (possible interception, "
                              "or the device was replaced: unpin the host key if that is expected)") from exc
        except (OSError, asyncssh.Error, TimeoutError) as exc:
            raise BackupError(f"SSH failed: {type(exc).__name__}") from exc  # never include credentials
        if result.exit_status not in (0, None):
            raise BackupError(f"Command exited with status {result.exit_status}")
        return str(result.stdout)


async def backup_node(db: AsyncSession, node: NetworkNode, client: Optional[SshClient] = None) -> Dict[str, Any]:
    """Fetch and store the config. Returns {"changed": bool, "snapshot_id": ...}. Caller commits."""
    config = get_ssh_config(node)
    if not config or not node.management_ip:
        raise BackupError("SSH credentials are not configured for this node")
    driver = driver_for(node.vendor)
    if driver is None:
        raise BackupError(f"No backup driver for vendor {node.vendor!r} (supported: MikroTik, Cisco)")
    command, patterns = driver
    client = client or AsyncSshClient()
    if not config.get("host_key") and hasattr(client, "fetch_host_key"):
        # Trust on first use: pin what the device presents now; any later change is refused.
        config = {**config, "host_key": await client.fetch_host_key(str(node.management_ip), config)}
        set_ssh_config(node, config)
        logger.info("Pinned SSH host key for node %s", node.id)
    raw = await client.run(str(node.management_ip), config, command)
    if len(raw.encode()) > MAX_CONFIG_BYTES:
        raise BackupError("Configuration is larger than the 2 MB limit")
    text = normalise(raw, patterns)
    if not text.strip():
        raise BackupError("Device returned an empty configuration")
    digest = hashlib.sha256(text.encode()).hexdigest()
    latest = (await db.execute(
        select(ConfigSnapshot).where(ConfigSnapshot.node_id == node.id).order_by(ConfigSnapshot.taken_at.desc(), ConfigSnapshot.id.desc()).limit(1)
    )).scalars().first()
    if latest and latest.sha256 == digest:
        return {"changed": False, "snapshot_id": latest.id}
    snapshot = ConfigSnapshot(node_id=node.id, sha256=digest, size_bytes=len(text.encode()), content_encrypted=encrypt(text))
    db.add(snapshot)
    await db.flush()
    return {"changed": latest is not None, "first": latest is None, "snapshot_id": snapshot.id}


def unified_diff(old: str, new: str, old_label: str, new_label: str) -> str:
    return "".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True), old_label, new_label, n=3))
