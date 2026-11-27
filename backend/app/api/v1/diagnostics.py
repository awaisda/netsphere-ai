from typing import List, Optional
from uuid import UUID
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from sqlalchemy.orm import selectinload
from app.api.deps import get_current_active_user, get_db, require_permission
from app.core.dispatch import dispatch_task
from app.core.exceptions import NotFoundError, ValidationError
from app.models import DiagnosticCheck, DiagnosticRun, DiagnosticResult, DiagnosticReport, DiagnosticRunStatusEnum, NetworkNode
from app.services.diagnostics import connectivity_test
from app.tasks.diagnostics import run_diagnostic_checks, run_diagnostic_in_new_session
from app.schemas import (
    DiagnosticCheckResponse, DiagnosticCheckListResponse,
    DiagnosticRunCreate, DiagnosticRunResponse, DiagnosticRunDetailResponse,
    DiagnosticResultResponse, DiagnosticReportResponse,
    ConnectivityTestRequest, ConnectivityTestResponse,
)

router = APIRouter(prefix="/diagnostics", tags=["Diagnostics"])


@router.get("/checks", response_model=DiagnosticCheckListResponse)
async def list_diagnostic_checks(
    current_user = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """List available diagnostic checks."""
    result = await db.execute(
        select(DiagnosticCheck).where(DiagnosticCheck.is_enabled == True).order_by(DiagnosticCheck.category, DiagnosticCheck.name)
    )
    return DiagnosticCheckListResponse(checks=result.scalars().all())


@router.get("/runs", response_model=List[DiagnosticRunResponse])
async def list_diagnostic_runs(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    current_user = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """List diagnostic runs."""
    query = select(DiagnosticRun).order_by(DiagnosticRun.created_at.desc())
    
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    query = query.offset((page - 1) * page_size).limit(page_size)
    result = await db.execute(query)
    return list(result.scalars().all())


@router.post("/runs", response_model=DiagnosticRunResponse, status_code=status.HTTP_201_CREATED)
async def create_diagnostic_run(
    run_data: DiagnosticRunCreate,
    current_user = Depends(require_permission("diagnostics", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Start diagnostic run."""
    if not (run_data.target_ip or run_data.target_node_id):
        raise ValidationError("Provide target_ip or target_node_id")
    run = DiagnosticRun(
        **run_data.model_dump(),
        initiated_by=current_user.id,
        status=DiagnosticRunStatusEnum.PENDING,
    )
    db.add(run)
    await db.commit()
    await db.refresh(run)

    # Celery when a broker is reachable, otherwise an in-process background task.
    await dispatch_task(run_diagnostic_checks, str(run.id), local_runner=run_diagnostic_in_new_session)
    return run


@router.get("/runs/{run_id}", response_model=DiagnosticRunDetailResponse)
async def get_diagnostic_run(
    run_id: UUID,
    current_user = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Get diagnostic run with results."""
    result = await db.execute(
        select(DiagnosticRun)
        .options(
            selectinload(DiagnosticRun.results).selectinload(DiagnosticResult.check),
            selectinload(DiagnosticRun.report),
        )
        .where(DiagnosticRun.id == run_id)
    )
    run = result.scalar_one_or_none()
    if not run:
        raise NotFoundError("Diagnostic Run", str(run_id))
    return run


@router.get("/runs/{run_id}/report", response_model=DiagnosticReportResponse)
async def get_diagnostic_report(
    run_id: UUID,
    current_user = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Get diagnostic report."""
    report = await db.execute(
        select(DiagnosticReport).where(DiagnosticReport.run_id == run_id)
    )
    report = report.scalar_one_or_none()
    if not report:
        raise NotFoundError("Diagnostic Report", str(run_id))
    return report


@router.post("/connectivity", response_model=ConnectivityTestResponse)
async def test_connectivity(
    test_data: ConnectivityTestRequest,
    current_user = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Test connectivity between nodes: topology path + live TCP/ICMP probe."""
    for node_id in (test_data.source, test_data.target):
        if await db.get(NetworkNode, node_id) is None:
            raise NotFoundError("Node", str(node_id))
    result = await connectivity_test(
        db, test_data.source, test_data.target, test_data.port, test_data.protocol
    )
    return ConnectivityTestResponse(**result)
