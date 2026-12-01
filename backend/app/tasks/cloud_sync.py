"""
Cloud provider sync tasks (thin Celery wrappers around app.services.cloud).
"""
import logging
from uuid import UUID

from celery import shared_task
from sqlalchemy import select

from app.core.database import db_manager
from app.tasks.runner import run_async
from app.models import CloudProvider

logger = logging.getLogger(__name__)


@shared_task
def sync_all_providers():
    """Sync all active cloud providers."""
    run_async(_sync_all_providers_async())


async def _sync_all_providers_async():
    from app.services.cloud import sync_provider

    async with db_manager.session() as db:
        providers = await db.execute(select(CloudProvider).where(CloudProvider.is_active.is_(True)))
        for provider in providers.scalars().all():
            try:
                async with db.begin_nested():
                    await sync_provider(db, provider)
            except Exception:
                logger.exception("Error syncing provider %s", provider.name)


@shared_task
def sync_provider_task(provider_id: str):
    """Sync a specific cloud provider."""
    run_async(sync_provider_in_new_session(provider_id))


async def sync_provider_in_new_session(provider_id: str) -> None:
    from app.services.cloud import sync_provider

    async with db_manager.session() as db:
        provider = await db.get(CloudProvider, UUID(provider_id))
        if provider:
            await sync_provider(db, provider)
