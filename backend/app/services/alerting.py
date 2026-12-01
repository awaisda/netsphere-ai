"""Raising alerts: maintenance-window suppression and delivery to notification channels (webhook, Slack).

Channel URLs are secrets (Slack/Teams webhook URLs grant posting rights): stored encrypted, never returned.
Outbound calls are SSRF-guarded: by default only public addresses are allowed and redirects are not followed.
"""
from __future__ import annotations

import asyncio
import ipaddress
import logging
import socket
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse
from uuid import UUID

import httpx
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.crypto import decrypt
from app.core.database import db_manager
from app.models import Alert, MaintenanceWindow, NetworkNode, NotificationChannel, NotificationLog

logger = logging.getLogger(__name__)
SEVERITY_RANK = {"info": 0, "warning": 1, "critical": 2}


class UnsafeUrl(ValueError):
    pass


async def assert_safe_url(url: str) -> None:
    """Refuse non-http(s) URLs and, unless WEBHOOK_ALLOW_PRIVATE, anything that resolves to a non-public address."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise UnsafeUrl("URL must be http(s) with a host name")
    if settings.WEBHOOK_ALLOW_PRIVATE:
        return
    host = parsed.hostname
    try:
        addresses = {ipaddress.ip_address(host)}
    except ValueError:
        try:
            infos = await asyncio.get_running_loop().getaddrinfo(host, parsed.port or 443, type=socket.SOCK_STREAM)
        except OSError as exc:
            raise UnsafeUrl("Host name does not resolve") from exc
        addresses = {ipaddress.ip_address(info[4][0]) for info in infos}
    if not addresses or any(not address.is_global for address in addresses):
        raise UnsafeUrl("Only public addresses are allowed (set WEBHOOK_ALLOW_PRIVATE for internal targets)")


async def in_maintenance(db: AsyncSession, node_id: Optional[UUID], now: Optional[datetime] = None) -> bool:
    now = now or datetime.now(timezone.utc)
    condition = MaintenanceWindow.node_id.is_(None) if node_id is None else or_(MaintenanceWindow.node_id.is_(None), MaintenanceWindow.node_id == node_id)
    return bool(await db.scalar(select(MaintenanceWindow.id).where(condition, MaintenanceWindow.starts_at <= now, MaintenanceWindow.ends_at > now).limit(1)))


async def raise_alert(db: AsyncSession, alert: Alert) -> bool:
    """Persist a new alert unless its node is in a maintenance window; queue it for notification after commit."""
    if await in_maintenance(db, alert.node_id):
        return False
    db.add(alert)
    await db.flush()
    db.info.setdefault("new_alerts", []).append(alert.id)
    return True


def _payload(kind: str, alert: Alert, node_name: str) -> Dict[str, Any]:
    note = (alert.annotations or {}).get("explanation") or f"{alert.metric_name} = {alert.current_value} (threshold {alert.threshold})"
    if kind == "slack":
        icon = {"critical": ":rotating_light:", "warning": ":warning:"}.get(alert.severity.value, ":information_source:")
        return {"text": f"{icon} *[{alert.severity.value.upper()}]* {node_name}: {note}"}
    return {
        "source": "netsphere", "event": "alert.firing",
        "alert": {"id": str(alert.id), "severity": alert.severity.value, "metric": alert.metric_name, "value": alert.current_value,
                  "threshold": alert.threshold, "node": node_name, "started_at": alert.starts_at.isoformat(), "summary": note},
    }


async def _deliver(channel: NotificationChannel, body: Dict[str, Any], client_factory) -> Optional[str]:
    """POST with two retries. Returns None on success, else a short error (never the URL)."""
    url = decrypt(channel.url_encrypted)
    try:
        await assert_safe_url(url)
    except UnsafeUrl as exc:
        return str(exc)
    last = "unknown error"
    for attempt in range(3):
        try:
            async with client_factory(timeout=5, follow_redirects=False) as http:
                response = await http.post(url, json=body)
            if response.status_code < 300:
                return None
            last = f"HTTP {response.status_code}"
            if response.status_code < 500 and response.status_code != 429:
                break  # a 4xx will not get better by retrying
        except httpx.HTTPError as exc:
            last = type(exc).__name__
        await asyncio.sleep(0.2 * (attempt + 1))
    return last


async def notify_alert_ids(alert_ids: List[UUID], client_factory=None) -> int:
    """Send newly raised alerts to every enabled channel whose minimum severity they reach. Never raises."""
    if not alert_ids:
        return 0
    client_factory = client_factory or httpx.AsyncClient
    sent = 0
    try:
        async with db_manager.session() as db:
            channels = (await db.execute(select(NotificationChannel).where(NotificationChannel.is_enabled.is_(True)))).scalars().all()
            for alert in (await db.execute(select(Alert).where(Alert.id.in_(alert_ids)))).scalars().all():
                node = await db.get(NetworkNode, alert.node_id) if alert.node_id else None
                for channel in channels:
                    if SEVERITY_RANK[alert.severity.value] < SEVERITY_RANK.get(channel.min_severity, 1):
                        continue
                    error = await _deliver(channel, _payload(channel.kind, alert, node.name if node else "unknown"), client_factory)
                    db.add(NotificationLog(channel_id=channel.id, alert_id=alert.id, status="sent" if error is None else "failed", error=error))
                    sent += error is None
    except Exception:
        logger.exception("Notification delivery crashed")
    return sent


async def flush_new_alerts(db: AsyncSession) -> int:
    """Call after the transaction that raised alerts has committed."""
    ids = db.info.pop("new_alerts", [])
    return await notify_alert_ids(ids)
