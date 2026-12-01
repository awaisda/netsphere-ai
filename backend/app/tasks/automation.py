"""
Automation tasks for background execution.
"""
import logging
from datetime import datetime, timezone
from uuid import UUID
from celery import shared_task
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.core.database import db_manager
from app.tasks.runner import run_async
from app.models import AutomationRun, AutomationJob, ApprovalRequest, ApprovalStatusEnum, AutomationRunStatusEnum

logger = logging.getLogger(__name__)


@shared_task(bind=True, max_retries=3, default_retry_delay=60)
def execute_automation_run(self, run_id: str):
    """Execute an automation run (same engine the API uses inline)."""
    from app.services.automation import execute_run_in_new_session

    run_async(execute_run_in_new_session(run_id))


@shared_task
def check_pending_approvals():
    """Check for expired approval requests."""
    run_async(_check_pending_approvals_async())


async def _check_pending_approvals_async():
    from sqlalchemy import update
    
    async with db_manager.session() as db:
        # Find expired approval requests
        now = datetime.now(timezone.utc)
        expired = await db.execute(
            select(ApprovalRequest).where(
                ApprovalRequest.status == ApprovalStatusEnum.PENDING,
                ApprovalRequest.expires_at < now
            )
        )
        
        for approval in expired.scalars().all():
            approval.status = ApprovalStatusEnum.EXPIRED
            approval.resolved_at = now
            
            # Update associated run
            run = await db.get(AutomationRun, approval.run_id)
            if run and run.status == AutomationRunStatusEnum.WAITING_APPROVAL:
                run.status = AutomationRunStatusEnum.CANCELLED
                run.error_message = "Approval request expired"
                run.completed_at = now
        
        await db.commit()
        logger.info(f"Processed {len(expired.all())} expired approval requests")


@shared_task
def run_scheduled_jobs():
    """Create runs for cron-scheduled jobs that are due (beat calls this every minute)."""
    for run_id in run_async(_run_scheduled_jobs_async()):
        execute_automation_run.delay(run_id)


async def _run_scheduled_jobs_async(now: datetime | None = None) -> list[str]:
    """Return ids of runs that are ready to execute; approval-gated runs only wait."""
    from datetime import timedelta

    from croniter import croniter

    from app.models import AutomationTriggerTypeEnum, ApprovalTypeEnum, User

    now = now or datetime.now(timezone.utc)
    ready: list[str] = []
    async with db_manager.session() as db:
        jobs = (await db.execute(
            select(AutomationJob).where(AutomationJob.is_enabled.is_(True), AutomationJob.schedule_cron.isnot(None))
        )).scalars().all()
        for job in jobs:
            try:
                due = croniter(job.schedule_cron, now).get_prev(datetime)
                if (now - due).total_seconds() >= 60:
                    continue
                already = await db.scalar(select(AutomationRun.id).where(
                    AutomationRun.job_id == job.id,
                    AutomationRun.trigger_type == AutomationTriggerTypeEnum.SCHEDULED,
                    AutomationRun.created_at >= due,
                ))
                if already:
                    continue
                run = AutomationRun(
                    job_id=job.id,
                    trigger_type=AutomationTriggerTypeEnum.SCHEDULED,
                    parameters=job.parameters or {},
                    dry_run=job.dry_run_by_default,
                )
                needs_approval = job.requires_approval and not run.dry_run
                if needs_approval:
                    run.status = AutomationRunStatusEnum.WAITING_APPROVAL
                    run.approval_requested_at = now
                else:
                    run.status = AutomationRunStatusEnum.PENDING
                db.add(run)
                await db.flush()
                if needs_approval:
                    approvers = (await db.execute(
                        select(User.id).where(User.is_superuser.is_(True), User.is_active.is_(True))
                    )).scalars().all()
                    db.add(ApprovalRequest(
                        run_id=run.id, approvers=list(approvers),
                        approval_type=ApprovalTypeEnum.ANY, expires_at=now + timedelta(hours=24),
                    ))
                else:
                    ready.append(str(run.id))
                logger.info("Scheduled job %s triggered (run %s)", job.name, run.id)
            except Exception:
                logger.exception("Error scheduling job %s", job.name)
    return ready
