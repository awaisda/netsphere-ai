"""Syslog pattern rules: turn log messages into alerts.

A rule matches messages with a simple wildcard pattern (`*` any text, `?` one character, case-insensitive),
optionally only above a severity, and fires when it matched at least `min_count` times within
`window_seconds` for one device. Wildcards instead of regular expressions on purpose: patterns are typed
by users, and a hostile regex could stall the server (ReDoS).
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Alert, AlertSeverityEnum, AlertStatusEnum, LogRule, NetworkNode, SyslogEvent

logger = logging.getLogger(__name__)
MAX_PATTERN = 200
MAX_WILDCARDS = 6


def validate_pattern(pattern: str) -> str:
    pattern = pattern.strip()
    if not pattern or len(pattern) > MAX_PATTERN:
        raise ValueError(f"pattern must be 1-{MAX_PATTERN} characters")
    if pattern.count("*") > MAX_WILDCARDS:
        raise ValueError(f"at most {MAX_WILDCARDS} '*' wildcards")
    if set(pattern) <= {"*", "?"}:
        raise ValueError("pattern must contain some literal text")
    return pattern


def like_pattern(pattern: str) -> str:
    """Wildcard pattern -> SQL LIKE pattern (escaping the characters LIKE treats specially)."""
    escaped = pattern.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return "%" + escaped.replace("*", "%").replace("?", "_") + "%"


def matches(pattern: str, message: str) -> bool:
    import fnmatch

    return fnmatch.fnmatchcase(message.lower(), f"*{pattern.lower()}*")


async def evaluate_new_events(db: AsyncSession, events: List[Dict[str, Any]], now: Optional[datetime] = None) -> int:
    """Called after a batch of syslog events was stored. Raises alerts for rules that crossed their threshold."""
    from app.services.alerting import raise_alert

    now = now or datetime.now(timezone.utc)
    rules = (await db.execute(select(LogRule).where(LogRule.is_enabled.is_(True)))).scalars().all()
    if not rules or not events:
        return 0
    raised = 0
    for rule in rules:
        seen = set()
        for event in events:
            if rule.max_severity is not None and event["severity"] > rule.max_severity:
                continue
            if not matches(rule.pattern, event["message"]):
                continue
            key = (event.get("node_id"), event["source_ip"])
            if key in seen:
                continue
            seen.add(key)
            node_id, source_ip = key
            where = [SyslogEvent.message.ilike(like_pattern(rule.pattern), escape="\\"),
                     SyslogEvent.received_at >= now - timedelta(seconds=rule.window_seconds)]
            if rule.max_severity is not None:
                where.append(SyslogEvent.severity <= rule.max_severity)
            where.append(SyslogEvent.node_id == node_id if node_id else SyslogEvent.source_ip == source_ip)
            count = await db.scalar(select(func.count()).select_from(SyslogEvent).where(*where)) or 0
            if count < rule.min_count:
                continue
            already = await db.scalar(select(Alert.id).where(
                Alert.status == AlertStatusEnum.FIRING, Alert.labels["log_rule"].astext == str(rule.id),
                (Alert.node_id == node_id) if node_id else (Alert.node_id.is_(None) & (Alert.labels["source_ip"].astext == str(source_ip))),
            ).limit(1))
            if already:
                continue
            node = await db.get(NetworkNode, node_id) if node_id else None
            sample = event["message"][:200]
            raised += await raise_alert(db, Alert(
                node_id=node_id, metric_name=f"syslog: {rule.name}"[:100], current_value=float(count), threshold=float(rule.min_count),
                severity=AlertSeverityEnum(rule.alert_severity), status=AlertStatusEnum.FIRING, starts_at=now,
                labels={"source": "syslog", "log_rule": str(rule.id), "source_ip": str(source_ip)},
                annotations={"rule_name": rule.name, "node_name": node.name if node else str(source_ip),
                             "explanation": f"{count} log messages matching '{rule.pattern}' in {rule.window_seconds}s from "
                                            f"{node.name if node else source_ip}; latest: {sample}"},
            ))
    return raised


async def resolve_quiet_alerts(db: AsyncSession, now: Optional[datetime] = None) -> int:
    """Resolve syslog alerts whose pattern has not matched for a whole window."""
    now = now or datetime.now(timezone.utc)
    rules = {str(r.id): r for r in (await db.execute(select(LogRule))).scalars()}
    resolved = 0
    for alert in (await db.execute(select(Alert).where(Alert.status == AlertStatusEnum.FIRING, Alert.labels["source"].astext == "syslog"))).scalars():
        rule = rules.get((alert.labels or {}).get("log_rule"))
        if rule is not None and rule.is_enabled:
            recent = await db.scalar(select(func.count()).select_from(SyslogEvent).where(
                SyslogEvent.message.ilike(like_pattern(rule.pattern), escape="\\"),
                SyslogEvent.received_at >= now - timedelta(seconds=rule.window_seconds),
                SyslogEvent.node_id == alert.node_id if alert.node_id else SyslogEvent.source_ip == (alert.labels or {}).get("source_ip"),
            )) or 0
            if recent >= 1:
                continue
        alert.status, alert.resolved_at = AlertStatusEnum.RESOLVED, now  # quiet, or the rule was disabled/removed
        resolved += 1
    return resolved
