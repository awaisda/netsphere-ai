"""Run async task bodies from synchronous Celery tasks."""
import asyncio
from typing import Any, Coroutine

from app.core.database import db_manager


def run_async(coro: Coroutine[Any, Any, Any]) -> Any:
    """asyncio.run() a task body, then drop the engine.

    Each asyncio.run() creates a new event loop; pooled asyncpg connections are bound
    to the loop that opened them, so the pool must not outlive the task's loop.
    """
    async def _wrapped():
        try:
            return await coro
        finally:
            await db_manager.close()

    return asyncio.run(_wrapped())
