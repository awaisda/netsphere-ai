"""
Report generation tasks.
"""
import logging
from datetime import datetime, timezone, timedelta
from uuid import UUID
from celery import shared_task
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from app.core.database import db_manager
from app.tasks.runner import run_async
from app.models import NetworkNode, Alert, SecurityAlert, DiagnosticRun, AutomationRun, AuditLog

logger = logging.getLogger(__name__)


@shared_task
def generate_daily_reports():
    """Generate daily summary reports."""
    run_async(_generate_daily_reports_async())


async def _generate_daily_reports_async():
    """Generate daily reports for the previous day."""
    async with db_manager.session() as db:
        yesterday = datetime.now(timezone.utc) - timedelta(days=1)
        start_of_day = yesterday.replace(hour=0, minute=0, second=0, microsecond=0)
        end_of_day = yesterday.replace(hour=23, minute=59, second=59, microsecond=999999)
        
        # Network topology summary
        total_nodes = await db.scalar(select(func.count(NetworkNode.id)))
        online_nodes = await db.scalar(
            select(func.count(NetworkNode.id)).where(NetworkNode.status == "online")
        )
        
        # Alert summary
        total_alerts = await db.scalar(
            select(func.count(Alert.id)).where(
                Alert.starts_at >= start_of_day,
                Alert.starts_at <= end_of_day
            )
        )
        critical_alerts = await db.scalar(
            select(func.count(Alert.id)).where(
                Alert.starts_at >= start_of_day,
                Alert.starts_at <= end_of_day,
                Alert.severity == "critical"
            )
        )
        
        # Security summary
        security_alerts = await db.scalar(
            select(func.count(SecurityAlert.id)).where(
                SecurityAlert.created_at >= start_of_day,
                SecurityAlert.created_at <= end_of_day
            )
        )
        
        # Diagnostics summary
        diagnostic_runs = await db.scalar(
            select(func.count(DiagnosticRun.id)).where(
                DiagnosticRun.created_at >= start_of_day,
                DiagnosticRun.created_at <= end_of_day
            )
        )
        
        # Automation summary
        automation_runs = await db.scalar(
            select(func.count(AutomationRun.id)).where(
                AutomationRun.created_at >= start_of_day,
                AutomationRun.created_at <= end_of_day
            )
        )
        
        report = {
            "date": yesterday.date().isoformat(),
            "topology": {
                "total_nodes": total_nodes,
                "online_nodes": online_nodes,
                "offline_nodes": total_nodes - online_nodes,
                "availability_pct": round(online_nodes / total_nodes * 100, 2) if total_nodes > 0 else 0,
            },
            "alerts": {
                "total": total_alerts,
                "critical": critical_alerts,
                "warning": total_alerts - critical_alerts,
            },
            "security": {
                "new_alerts": security_alerts,
            },
            "diagnostics": {
                "runs_completed": diagnostic_runs,
            },
            "automation": {
                "runs_executed": automation_runs,
            },
        }
        
        logger.info(f"Daily report generated: {report}")
        
        # Store report in audit log or send via email/webhook
        audit = AuditLog(
            action="daily_report_generated",
            resource_type="report",
            new_values=report,
            ip_address="127.0.0.1",
            status="success",
        )
        db.add(audit)
        await db.commit()


@shared_task
def generate_weekly_reports():
    """Generate weekly summary reports."""
    run_async(_generate_weekly_reports_async())


async def _generate_weekly_reports_async():
    """Generate weekly reports."""
    logger.info("Weekly report generation executed (placeholder)")


@shared_task
def generate_monthly_reports():
    """Generate monthly summary reports."""
    run_async(_generate_monthly_reports_async())


async def _generate_monthly_reports_async():
    """Generate monthly reports."""
    logger.info("Monthly report generation executed (placeholder)")


@shared_task
def generate_on_demand_report(report_type: str, parameters: dict):
    """Generate on-demand report."""
    run_async(_generate_on_demand_report_async(report_type, parameters))


async def _generate_on_demand_report_async(report_type: str, parameters: dict):
    """Generate on-demand report."""
    logger.info(f"On-demand report: {report_type} with params {parameters}")