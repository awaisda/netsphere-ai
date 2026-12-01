"""
Maintenance tasks for system health.
"""
import logging
from datetime import datetime, timezone, timedelta
from celery import shared_task
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete, func
from app.core.database import db_manager
from app.tasks.runner import run_async
from app.models import (
    Session as SessionModel, AuditLog, SyslogEvent, DeviceMetric, SecurityEvent,
    NodeStatusHistory, DiagnosticRun, AutomationRun, ApprovalRequest
)

logger = logging.getLogger(__name__)


@shared_task
def check_node_status():
    """Check and update node statuses."""
    run_async(_check_node_status_async())


async def _check_node_status_async():
    """Check node connectivity and update status."""
    from app.models import NetworkNode, NodeStatusEnum
    import subprocess
    
    async with db_manager.session() as db:
        nodes = await db.execute(
            select(NetworkNode).where(NetworkNode.management_ip.isnot(None), NetworkNode.snmp_config_encrypted.is_(None))
        )
        
        for node in nodes.scalars().all():
            try:
                # Ping the node
                result = subprocess.run(
                    ["ping", "-c", "1", "-W", "2", str(node.management_ip)],
                    capture_output=True,
                    timeout=5
                )
                
                new_status = NodeStatusEnum.ONLINE if result.returncode == 0 else NodeStatusEnum.OFFLINE
                
                if new_status != node.status:
                    # Record status change
                    history = NodeStatusHistory(
                        node_id=node.id,
                        status=new_status,
                        response_time_ms=0,  # Could parse from ping output
                    )
                    db.add(history)
                    
                    node.status = new_status
                    logger.info(f"Node {node.name} status changed to {new_status.value}")
                    
            except Exception as e:
                logger.error(f"Error checking node {node.name}: {e}")
        
        await db.commit()


@shared_task
def cleanup_old_data():
    """Clean up old data based on retention policies."""
    run_async(_cleanup_old_data_async())


async def _cleanup_old_data_async():
    """Clean up old data."""
    from sqlalchemy import text

    async with db_manager.session() as db:
        now = datetime.now(timezone.utc)
        
        # Clean up revoked sessions older than 30 days
        cutoff = now - timedelta(days=30)
        await db.execute(
            delete(SessionModel).where(
                SessionModel.revoked_at.isnot(None),
                SessionModel.revoked_at < cutoff
            )
        )
        
        # Clean up expired sessions
        await db.execute(
            delete(SessionModel).where(
                SessionModel.expires_at < now
            )
        )
        
        # Clean up old audit logs (keep 1 year); the append-only trigger allows it only when flagged.
        await db.execute(text("SET LOCAL app.audit_retention = 'on'"))
        audit_cutoff = now - timedelta(days=365)
        await db.execute(
            delete(AuditLog).where(AuditLog.created_at < audit_cutoff)
        )
        
        from app.config_retention import syslog_cutoff

        await db.execute(delete(SyslogEvent).where(SyslogEvent.received_at < syslog_cutoff(now)))

        # Clean up old security events (keep 90 days)
        security_cutoff = now - timedelta(days=90)
        await db.execute(
            delete(SecurityEvent).where(SecurityEvent.detected_at < security_cutoff)
        )
        
        # Clean up old node status history (keep 30 days)
        history_cutoff = now - timedelta(days=30)
        await db.execute(
            delete(NodeStatusHistory).where(NodeStatusHistory.checked_at < history_cutoff)
        )
        
        # Raw samples are short-lived; hourly rollups (400 days) carry the history.
        from app.core.config import settings
        from app.services.rollup import purge_raw

        await purge_raw(db, settings.METRICS_RAW_RETENTION_DAYS, now)
        await db.execute(text("DELETE FROM metric_rollups_hourly WHERE bucket < :cutoff"), {"cutoff": now - timedelta(days=400)})
        
        await db.commit()
        logger.info("Old data cleanup completed")


@shared_task
def vacuum_database():
    """Run database vacuum (placeholder - requires superuser)."""
    logger.info("Database vacuum task executed (requires manual intervention)")


@shared_task
def check_disk_space():
    """Check disk space and alert if low."""
    import shutil
    
    total, used, free = shutil.disk_usage("/")
    free_pct = (free / total) * 100
    
    if free_pct < 10:
        logger.warning(f"Low disk space: {free_pct:.1f}% free")
        # Could create alert here
    elif free_pct < 20:
        logger.info(f"Disk space getting low: {free_pct:.1f}% free")