"""Cron scheduling creates runs, respects approval gating, never double-fires (P0-8)."""
from datetime import datetime, timezone

from tests.integration.test_api_flows import client  # noqa: F401

import pytest
from sqlalchemy import select

pytestmark = pytest.mark.asyncio(loop_scope="session")



async def _job(db, name, **kw):
    from app.models import AutomationJob, AutomationJobTypeEnum

    job = AutomationJob(name=name, job_type=list(AutomationJobTypeEnum)[0], schedule_cron="* * * * *", **kw)
    db.add(job)
    await db.flush()
    return job


async def test_due_job_runs_once_and_approval_gated_job_waits(client):
    from app.core.database import db_manager
    from app.models import ApprovalRequest, AutomationRun, AutomationRunStatusEnum
    from app.tasks.automation import _run_scheduled_jobs_async

    now = datetime.now(timezone.utc)  # "* * * * *" is always due within the last minute
    async with db_manager.session() as db:
        plain = await _job(db, "sched-plain", dry_run_by_default=False)
        gated = await _job(db, "sched-gated", dry_run_by_default=False, requires_approval=True)
        dry_gated = await _job(db, "sched-dry", dry_run_by_default=True, requires_approval=True)
        ids = (plain.id, gated.id, dry_gated.id)

    ready = await _run_scheduled_jobs_async(now)
    async with db_manager.session() as db:
        runs = {r.job_id: r for r in (await db.execute(select(AutomationRun).where(AutomationRun.job_id.in_(ids)))).scalars()}
        assert runs[ids[0]].status == AutomationRunStatusEnum.PENDING and str(runs[ids[0]].id) in ready
        assert runs[ids[1]].status == AutomationRunStatusEnum.WAITING_APPROVAL and str(runs[ids[1]].id) not in ready
        assert runs[ids[2]].status == AutomationRunStatusEnum.PENDING  # dry runs need no approval
        approval = (await db.execute(select(ApprovalRequest).where(ApprovalRequest.run_id == runs[ids[1]].id))).scalars().one()
        assert approval.expires_at > now

    # Same minute again: no duplicate runs.
    assert await _run_scheduled_jobs_async(now) == []
