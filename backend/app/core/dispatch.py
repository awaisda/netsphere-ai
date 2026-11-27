"""Background task dispatch helpers.

Celery is used when the broker is reachable. In small development setups
without Redis the same work is executed in a background asyncio task (or
eagerly, where the caller opts in) so endpoints keep working.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Callable, Optional, Set
from urllib.parse import urlparse

import redis.asyncio as aioredis

from app.core.config import settings

logger = logging.getLogger(__name__)
_background_tasks: Set[asyncio.Task] = set()


def _redis_url_without_db(url: str) -> str:
    parsed = urlparse(url)
    return f"{parsed.scheme}://{parsed.hostname or 'localhost'}:{parsed.port or 6379}"


async def broker_available() -> bool:
    """Fast Redis ping used to decide between Celery and inline execution."""
    client = aioredis.from_url(
        _redis_url_without_db(settings.CELERY_BROKER_URL),
        socket_connect_timeout=0.5,
        socket_timeout=0.5,
    )
    try:
        await client.ping()
        return True
    except Exception:
        return False
    finally:
        try:
            await client.aclose()
        except Exception:
            pass


def _track(task: asyncio.Task) -> None:
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)


async def dispatch_task(
    celery_task,
    *args,
    local_runner: Optional[Callable[..., object]] = None,
) -> str:
    """Dispatch to Celery or fall back to an in-process background runner.

    Returns ``"celery"``, ``"inline"`` or ``"unavailable"``.
    """
    if await broker_available():
        try:
            await asyncio.to_thread(celery_task.delay, *args)
            return "celery"
        except Exception as exc:
            logger.warning("Celery dispatch failed, falling back inline: %s", exc)

    if local_runner is not None:
        result = local_runner(*args)
        if asyncio.iscoroutine(result):
            _track(asyncio.create_task(result))
        return "inline"
    return "unavailable"
