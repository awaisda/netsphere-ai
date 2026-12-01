"""Scheduled configuration backups."""
import asyncio
import logging

from celery import shared_task
from sqlalchemy import select

from app.core.database import db_manager
from app.core.websocket import broadcast_event
from app.models import NetworkNode
from app.services.config_backup import BackupError, backup_node
from app.tasks.runner import run_async

logger = logging.getLogger(__name__)


@shared_task
def backup_all_configs():
    """Back up every node with SSH credentials (beat: daily)."""
    return run_async(backup_all(None))


async def backup_all(client, concurrency: int = 5) -> dict:
    async with db_manager.session() as db:
        ids = list((await db.execute(select(NetworkNode.id).where(NetworkNode.ssh_config_encrypted.isnot(None)))).scalars())
    gate = asyncio.Semaphore(concurrency)
    summary = {"changed": 0, "unchanged": 0, "failed": 0}

    async def one(node_id):
        async with gate:
            try:
                async with db_manager.session() as db:
                    node = await db.get(NetworkNode, node_id)
                    outcome = await backup_node(db, node, client)
                summary["changed" if outcome.get("changed") or outcome.get("first") else "unchanged"] += 1
                if outcome.get("changed"):
                    await broadcast_event("config.changed", {"node_id": str(node_id), "snapshot_id": outcome["snapshot_id"]})
            except BackupError as exc:
                summary["failed"] += 1
                logger.warning("Config backup failed for %s: %s", node_id, exc)
            except Exception:
                summary["failed"] += 1
                logger.exception("Config backup crashed for %s", node_id)

    await asyncio.gather(*(one(node_id) for node_id in ids))
    return summary
