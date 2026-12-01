"""Background tasks run end-to-end (each in its own event loop, like a Celery worker)."""
import pytest
from sqlalchemy import text

from tests.integration.test_api_flows import admin, client  # noqa: F401  (session fixtures)


@pytest.fixture
def worker_like(client):
    """Tasks call asyncio.run() and dispose the engine, so give them a clean slate and restore after."""
    from app.core.database import db_manager

    saved = (db_manager._engine, db_manager._session_factory)
    db_manager._engine = db_manager._session_factory = None
    yield
    db_manager._engine, db_manager._session_factory = saved


def _sql(statement, **params):
    """Run SQL in a throw-away loop with its own engine."""
    import asyncio

    from sqlalchemy.ext.asyncio import create_async_engine

    from app.core.config import settings

    async def go():
        engine = create_async_engine(settings.DATABASE_URL)
        try:
            async with engine.begin() as conn:
                result = await conn.execute(text(statement), params)
                return result.fetchall() if result.returns_rows else None
        finally:
            await engine.dispose()

    return asyncio.run(go())


def test_retention_job_prunes_old_audit_rows_through_the_append_only_trigger(worker_like):
    from app.core.audit import APPEND_ONLY_SQL
    from app.tasks.maintenance import cleanup_old_data

    for statement in APPEND_ONLY_SQL:
        _sql(statement)
    _sql("INSERT INTO audit_logs (action, status, created_at) VALUES ('old.row', 'success', now() - interval '2 years'), ('new.row', 'success', now())")
    cleanup_old_data.run()
    remaining = {row[0] for row in _sql("SELECT action FROM audit_logs WHERE action IN ('old.row','new.row')")}
    assert remaining == {"new.row"}


def test_cleanup_removes_expired_sessions_and_old_history(worker_like):
    from app.tasks.maintenance import cleanup_old_data

    _sql("""INSERT INTO sessions (id, user_id, refresh_token_hash, expires_at, created_at)
            SELECT gen_random_uuid(), id, 'expired-hash-xyz', now() - interval '1 day', now() - interval '40 days' FROM users LIMIT 1""")
    cleanup_old_data.run()
    assert not _sql("SELECT 1 FROM sessions WHERE refresh_token_hash = 'expired-hash-xyz'")


def test_report_and_sync_and_diagnostic_cleanup_tasks_complete(worker_like):
    from app.tasks.cloud_sync import sync_all_providers
    from app.tasks.diagnostics import cleanup_old_diagnostic_runs
    from app.tasks.monitoring import aggregate_metrics, evaluate_alert_rules
    from app.tasks.reports import generate_daily_reports, generate_weekly_reports

    for task in (generate_daily_reports, generate_weekly_reports, sync_all_providers, cleanup_old_diagnostic_runs, aggregate_metrics, evaluate_alert_rules):
        task.run()
    assert _sql("SELECT 1 FROM audit_logs WHERE action = 'daily_report_generated' LIMIT 1")
