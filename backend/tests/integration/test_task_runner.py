"""Celery task bodies run back-to-back in fresh event loops (P0-7)."""
import pytest


@pytest.fixture
def isolate_engine():
    """run_async disposes db_manager's engine; restore a fresh one for the async suite."""
    from app.core.database import db_manager

    saved = (db_manager._engine, db_manager._session_factory)
    db_manager._engine = db_manager._session_factory = None
    yield
    db_manager._engine, db_manager._session_factory = saved


def test_three_tasks_run_sequentially_in_separate_loops(isolate_engine):
    from app.tasks.automation import check_pending_approvals
    from app.tasks.monitoring import cleanup_old_alerts

    # Before the fix, the 2nd asyncio.run() reused pooled connections bound to a closed loop.
    for task in (check_pending_approvals, cleanup_old_alerts, check_pending_approvals):
        task.run()
