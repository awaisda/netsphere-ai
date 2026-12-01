from typing import List, Optional
from uuid import UUID
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from sqlalchemy.orm import selectinload
from app.api.deps import get_current_active_user, get_db, require_fresh_mfa_session, require_human_session, require_permission
from app.core.dispatch import dispatch_task
from app.core.exceptions import ForbiddenError, NotFoundError, ValidationError
from app.models import (
    AutomationJob, AutomationRun, ApprovalRequest, User,
    ApprovalStatusEnum, ApprovalTypeEnum, AutomationRunStatusEnum, AutomationTriggerTypeEnum,
)
from app.schemas import (
    AutomationJobCreate, AutomationJobUpdate, AutomationJobResponse, AutomationJobListResponse,
    AutomationRunCreate, AutomationRunResponse, AutomationRunDetailResponse, AutomationRunListResponse,
    ApprovalRequestResponse,
)

router = APIRouter(prefix="/automation", tags=["Automation"])


@router.get("/jobs", response_model=AutomationJobListResponse)
async def list_automation_jobs(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    current_user = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """List automation jobs."""
    query = select(AutomationJob).order_by(AutomationJob.created_at.desc())
    
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    query = query.offset((page - 1) * page_size).limit(page_size)
    result = await db.execute(query)
    jobs = result.scalars().all()
    
    return AutomationJobListResponse(jobs=jobs)


@router.post("/jobs", response_model=AutomationJobResponse, status_code=status.HTTP_201_CREATED)
async def create_automation_job(
    job_data: AutomationJobCreate,
    current_user = Depends(require_permission("automation", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Create automation job."""
    job = AutomationJob(
        **job_data.model_dump(),
        created_by=current_user.id,
    )
    db.add(job)
    await db.commit()
    await db.refresh(job)
    return job


@router.get("/jobs/{job_id}", response_model=AutomationJobResponse)
async def get_automation_job(
    job_id: UUID,
    current_user = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Get automation job."""
    job = await db.get(AutomationJob, job_id)
    if not job:
        raise NotFoundError("Automation Job", str(job_id))
    return job


@router.patch("/jobs/{job_id}", response_model=AutomationJobResponse)
async def update_automation_job(
    job_id: UUID,
    job_data: AutomationJobUpdate,
    current_user = Depends(require_permission("automation", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Update automation job (only the fields sent change)."""
    job = await db.get(AutomationJob, job_id)
    if not job:
        raise NotFoundError("Automation Job", str(job_id))
    
    for field, value in job_data.model_dump(exclude_unset=True).items():
        setattr(job, field, value)
    
    await db.commit()
    await db.refresh(job)
    return job


@router.delete("/jobs/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_automation_job(
    job_id: UUID,
    current_user = Depends(require_permission("automation", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Delete automation job."""
    job = await db.get(AutomationJob, job_id)
    if not job:
        raise NotFoundError("Automation Job", str(job_id))
    
    await db.delete(job)
    await db.commit()
    return


async def _start_run(run: AutomationRun) -> str:
    """Hand a run to Celery, or execute it in-process when no worker is available."""
    from app.services.automation import execute_run_in_new_session
    from app.tasks.automation import execute_automation_run

    return await dispatch_task(
        execute_automation_run, str(run.id), local_runner=execute_run_in_new_session
    )


async def _approver_ids(db: AsyncSession, requester_id: UUID) -> List[UUID]:
    """Active superusers other than the requester (four-eyes; never the requester)."""
    result = await db.execute(select(User.id).where(User.is_superuser.is_(True), User.is_active.is_(True)))
    return [user_id for user_id in result.scalars().all() if user_id != requester_id]


@router.post("/jobs/{job_id}/run", response_model=AutomationRunResponse, status_code=status.HTTP_201_CREATED)
async def run_automation_job(
    job_id: UUID,
    run_data: AutomationRunCreate,
    current_user = Depends(require_permission("automation", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Trigger a job run.

    Jobs with ``requires_approval`` and a non-dry run wait for an approver;
    everything else starts immediately (Celery if available, otherwise inline).
    """
    job = await db.get(AutomationJob, job_id)
    if not job:
        raise NotFoundError("Automation Job", str(job_id))
    if not job.is_enabled:
        raise ValidationError("Automation job is disabled")

    now = datetime.now(timezone.utc)
    run = AutomationRun(
        job_id=job_id,
        trigger_type=AutomationTriggerTypeEnum.MANUAL,
        parameters=run_data.parameters,
        dry_run=run_data.dry_run,
    )
    needs_approval = job.requires_approval and not run_data.dry_run
    if needs_approval:
        run.status = AutomationRunStatusEnum.WAITING_APPROVAL
        run.approval_requested_at = now
    else:
        run.status = AutomationRunStatusEnum.PENDING
    db.add(run)
    await db.flush()  # assigns run.id, needed by the approval request below

    if needs_approval:
        db.add(
            ApprovalRequest(
                run_id=run.id,
                requested_by=current_user.id,
                approvers=await _approver_ids(db, current_user.id),
                approval_type=ApprovalTypeEnum.ANY,
                expires_at=now + timedelta(hours=24),
            )
        )

    await db.commit()
    await db.refresh(run)
    if not needs_approval:
        await _start_run(run)
    return run


@router.get("/runs", response_model=AutomationRunListResponse)
async def list_automation_runs(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    current_user = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """List automation runs."""
    query = select(AutomationRun).order_by(AutomationRun.created_at.desc())
    
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    query = query.offset((page - 1) * page_size).limit(page_size)
    result = await db.execute(query)
    runs = result.scalars().all()
    
    return AutomationRunListResponse(runs=runs)


@router.get("/runs/{run_id}", response_model=AutomationRunDetailResponse)
async def get_automation_run(
    run_id: UUID,
    current_user = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Get automation run details."""
    result = await db.execute(
        select(AutomationRun)
        .options(selectinload(AutomationRun.job), selectinload(AutomationRun.approval_requests))
        .where(AutomationRun.id == run_id)
    )
    run = result.scalar_one_or_none()
    if not run:
        raise NotFoundError("Automation Run", str(run_id))
    return run


async def _pending_approval(db: AsyncSession, run_id: UUID, user) -> tuple:
    run = await db.get(AutomationRun, run_id)
    if not run:
        raise NotFoundError("Automation Run", str(run_id))
    if run.status != AutomationRunStatusEnum.WAITING_APPROVAL:
        raise HTTPException(status_code=400, detail="Run not waiting for approval")

    result = await db.execute(
        select(ApprovalRequest).where(
            ApprovalRequest.run_id == run_id,
            ApprovalRequest.status == ApprovalStatusEnum.PENDING,
        )
    )
    approval = result.scalars().first()
    if approval is None:
        raise HTTPException(status_code=400, detail="No pending approval request for this run")
    if approval.expires_at and approval.expires_at < datetime.now(timezone.utc):
        approval.status = ApprovalStatusEnum.EXPIRED
        run.status = AutomationRunStatusEnum.CANCELLED
        run.error_message = "Approval request expired"
        await db.commit()
        raise HTTPException(status_code=400, detail="Approval request has expired")
    if not user.is_superuser and user.id not in (approval.approvers or []):
        raise ForbiddenError("You are not an approver for this run")
    return run, approval


@router.post("/runs/{run_id}/approve")
async def approve_automation_run(
    run_id: UUID,
    _session_user = Depends(require_fresh_mfa_session),
    current_user = Depends(require_permission("automation", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Approve a run waiting for approval and start it."""
    run, approval = await _pending_approval(db, run_id, current_user)
    if approval.requested_by == current_user.id:
        raise ForbiddenError("You requested this run; a different MFA-verified user must approve it.", code="SELF_APPROVAL_FORBIDDEN")
    now = datetime.now(timezone.utc)
    run.status = AutomationRunStatusEnum.PENDING
    run.approved_at = now
    run.approved_by = current_user.id
    approval.status = ApprovalStatusEnum.APPROVED
    approval.resolved_at = now
    await db.commit()

    mode = await _start_run(run)
    return {"message": "Run approved", "execution": mode}


class RejectRequest(BaseModel):
    reason: Optional[str] = None


@router.post("/runs/{run_id}/reject")
async def reject_automation_run(
    run_id: UUID,
    body: Optional[RejectRequest] = None,
    reason: Optional[str] = Query(None, description="Deprecated: send {reason} in the body"),
    _session_user = Depends(require_human_session),
    current_user = Depends(require_permission("automation", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Reject a run waiting for approval."""
    run, approval = await _pending_approval(db, run_id, current_user)
    reason_text = (body.reason if body and body.reason else reason) or "No reason given"
    now = datetime.now(timezone.utc)
    run.status = AutomationRunStatusEnum.CANCELLED
    run.error_message = f"Rejected: {reason_text}"
    run.completed_at = now
    approval.status = ApprovalStatusEnum.REJECTED
    approval.resolved_at = now
    await db.commit()
    return {"message": "Run rejected"}
