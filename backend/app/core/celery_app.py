"""
Celery configuration for NetSphere AI background tasks.
"""
from celery import Celery
from app.core.config import settings

# Create Celery app
celery_app = Celery(
    "netsphere",
    broker=settings.CELERY_BROKER_URL,
    backend=settings.CELERY_RESULT_BACKEND,
    include=[
        "app.tasks.diagnostics",
        "app.tasks.automation",
        "app.tasks.cloud_sync",
        "app.tasks.reports",
        "app.tasks.maintenance",
        "app.tasks.monitoring",
    ],
)

# Configuration
celery_app.conf.update(
    task_serializer=settings.CELERY_TASK_SERIALIZER,
    result_serializer=settings.CELERY_RESULT_SERIALIZER,
    accept_content=settings.CELERY_ACCEPT_CONTENT,
    timezone=settings.CELERY_TIMEZONE,
    enable_utc=settings.CELERY_ENABLE_UTC,
    task_track_started=True,
    task_time_limit=3600,  # 1 hour max
    task_soft_time_limit=3000,  # 50 min soft limit
    worker_prefetch_multiplier=4,
    worker_max_tasks_per_child=1000,
    result_expires=86400,  # 24 hours
    result_compression="gzip",
    task_compression="gzip",
    # Beat schedule for periodic tasks
    beat_schedule={
        "backup-device-configs": {
            "task": "app.tasks.config_backup.backup_all_configs",
            "schedule": 86400.0,
        },
        "resolve-log-alerts": {
            "task": "app.tasks.monitoring.resolve_log_alerts",
            "schedule": 300.0,
        },
        "rollup-metrics": {
            "task": "app.tasks.monitoring.rollup_metrics",
            "schedule": 600.0,
        },
        "detect-anomalies": {
            "task": "app.tasks.monitoring.detect_anomalies",
            "schedule": 300.0,
        },
        "poll-snmp-devices": {
            "task": "app.tasks.polling.poll_snmp_devices",
            "schedule": 60.0,
        },
        "run-scheduled-jobs": {
            "task": "app.tasks.automation.run_scheduled_jobs",
            "schedule": 60.0,
        },
        "expire-pending-approvals": {
            "task": "app.tasks.automation.check_pending_approvals",
            "schedule": 300.0,
        },
        # Run every 5 minutes
        "check-alert-rules": {
            "task": "app.tasks.monitoring.evaluate_alert_rules",
            "schedule": 300.0,
        },
        # Run every hour
        "sync-cloud-providers": {
            "task": "app.tasks.cloud_sync.sync_all_providers",
            "schedule": 3600.0,
        },
        # Run daily at 2 AM
        "generate-daily-reports": {
            "task": "app.tasks.reports.generate_daily_reports",
            "schedule": 86400.0,
        },
        # Run every 10 minutes
        "check-node-status": {
            "task": "app.tasks.maintenance.check_node_status",
            "schedule": 600.0,
        },
        # Run every 30 minutes
        "cleanup-old-data": {
            "task": "app.tasks.maintenance.cleanup_old_data",
            "schedule": 1800.0,
        },
    },
)

# Auto-discover tasks
celery_app.autodiscover_tasks()


@celery_app.task(bind=True, ignore_result=True)
def debug_task(self):
    """Debug task for testing."""
    print(f"Request: {self.request!r}")


if __name__ == "__main__":
    celery_app.start()