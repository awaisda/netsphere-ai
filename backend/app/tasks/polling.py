"""Scheduled SNMP polling."""
import asyncio
import logging

from celery import shared_task
from sqlalchemy import select

from app.core.config import settings
from app.core.database import db_manager
from app.models import NetworkNode
from app.services.polling import discover_links, poll_node
from app.tasks.runner import run_async

logger = logging.getLogger(__name__)


def chunked(items: list, size: int) -> list:
    return [items[i:i + size] for i in range(0, len(items), max(1, size))]


async def pollable_node_ids() -> list:
    async with db_manager.session() as db:
        return [str(i) for i in (await db.execute(
            select(NetworkNode.id).where(NetworkNode.snmp_config_encrypted.isnot(None), NetworkNode.management_ip.isnot(None))
        )).scalars()]


@shared_task
def poll_snmp_devices():
    """Beat entry (every minute): fan the devices out as chunks so every Celery worker shares the load."""
    ids = run_async(pollable_node_ids())
    for chunk in chunked(ids, settings.POLL_CHUNK_SIZE):
        poll_chunk.delay(chunk)
    return len(ids)


@shared_task
def poll_chunk(node_ids: list):
    return run_async(poll_all_nodes(node_ids=node_ids))


async def poll_all_nodes(client=None, concurrency: int = 20, node_ids: list | None = None) -> int:
    ids = node_ids if node_ids is not None else await pollable_node_ids()
    gate = asyncio.Semaphore(concurrency)

    async def one(node_id):
        async with gate:  # one session per node: a failing device must not roll back the others
            try:
                async with db_manager.session() as db:
                    node = await db.get(NetworkNode, node_id)
                    result = await poll_node(db, node, client)
                    if result.reachable:
                        await discover_links(db, node, client)
            except Exception:
                logger.exception("Polling node %s failed", node_id)

    await asyncio.gather(*(one(node_id) for node_id in ids))
    return len(ids)
