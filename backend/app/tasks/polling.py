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


@shared_task
def poll_snmp_devices():
    """Poll every node that has SNMP configured (beat: every minute)."""
    return run_async(poll_all_nodes())


async def poll_all_nodes(client=None, concurrency: int = 20) -> int:
    async with db_manager.session() as db:
        ids = list((await db.execute(
            select(NetworkNode.id).where(NetworkNode.snmp_config_encrypted.isnot(None), NetworkNode.management_ip.isnot(None))
        )).scalars())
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
