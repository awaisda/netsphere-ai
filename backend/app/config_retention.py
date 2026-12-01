from datetime import datetime, timedelta

from app.core.config import settings


def syslog_cutoff(now: datetime) -> datetime:
    return now - timedelta(days=settings.SYSLOG_RETENTION_DAYS)
