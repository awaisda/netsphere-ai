"""
Diagnostic tasks for background execution.
"""
import logging
from datetime import datetime, timezone
from uuid import UUID
from celery import shared_task
from app.core.database import db_manager
from app.tasks.runner import run_async
from app.models import DiagnosticRun, DiagnosticRunStatusEnum

logger = logging.getLogger(__name__)


@shared_task(bind=True, max_retries=3, default_retry_delay=60)
def run_diagnostic_checks(self, run_id: str):
    """Run diagnostic checks for a diagnostic run (shared engine in app.services.diagnostics)."""
    run_async(run_diagnostic_in_new_session(run_id))


async def run_diagnostic_in_new_session(run_id: str) -> None:
    from app.services.diagnostics import run_diagnostic_run

    async with db_manager.session() as db:
        try:
            await run_diagnostic_run(db, UUID(run_id))
        except Exception as exc:
            logger.exception("Diagnostic run %s failed", run_id)
            await db.rollback()
            run = await db.get(DiagnosticRun, UUID(run_id))
            if run is not None:
                run.status = DiagnosticRunStatusEnum.FAILED
                run.completed_at = datetime.now(timezone.utc)
                run.description = ((run.description or "") + f"\nError: {exc}").strip()


@shared_task
def cleanup_old_diagnostic_runs(days: int = 30):
    """Clean up old diagnostic runs."""
    run_async(_cleanup_old_diagnostic_runs_async(days))


async def _cleanup_old_diagnostic_runs_async(days: int):
    from datetime import timedelta
    from sqlalchemy import delete
    
    async with db_manager.session() as db:
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        
        # Delete old runs (cascades to results and reports)
        await db.execute(
            delete(DiagnosticRun).where(DiagnosticRun.created_at < cutoff)
        )
        await db.commit()
        
        logger.info(f"Cleaned up diagnostic runs older than {days} days")