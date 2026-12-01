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
    """Run scheduled automation jobs."""
    run_async(_run_scheduled_jobs_async())


async def _run_scheduled_jobs_async():
    from croniter import croniter
    
    async with db_manager.session() as db:
        jobs = await db.execute(
            select(AutomationJob).where(
                AutomationJob.is_enabled == True,
                AutomationJob.schedule_cron.isnot(None)
            )
        )
        
        now = datetime.now(timezone.utc)
        
        for job in jobs.scalars().all():
            try:
                cron = croniter(job.schedule_cron, now)
                # Check if job should run now (within last minute)
                prev_run = cron.get_prev(datetime)
                if (now - prev_run).total_seconds() < 60:
                    # Create run
                    run = AutomationRun(
                        job_id=job.id,
                        trigger_type="scheduled",
                        parameters=job.parameters,
                        dry_run=job.dry_run_by_default,
                    )
                    
                    if job.requires_approval:
                        run.status = AutomationRunStatusEnum.WAITING_APPROVAL
                        run.approval_requested_at = now
                        
                        approval = ApprovalRequest(
                            run_id=run.id,
                            approvers=job.parameters.get("approvers", []),
                            approval_type=job.parameters.get("approval_type", "any"),
                            expires_at=now.replace(hour=23, minute=59),
                        )
                        db.add(approval)
                    else:
                        run.status = AutomationRunStatusEnum.RUNNING
                        run.started_at = now
                    
                    db.add(run)
                    await db.flush()
                    
                    logger.info(f"Scheduled job {job.name} triggered (run: {run.id})")
            except Exception as e:
                logger.exception(f"Error scheduling job {job.name}: {e}")
        
        await db.commit()