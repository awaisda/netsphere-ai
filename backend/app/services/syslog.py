"""Syslog receiver (UDP, RFC 3164 and RFC 5424) storing events in `syslog_events`.

Syslog text is attacker-influenced device output: it is stored as data, truncated and
stripped of control characters, and any AI tool that reads it must wrap it as untrusted.
"""
from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select

from app.core.database import db_manager
from app.models import NetworkNode, SyslogEvent

logger = logging.getLogger(__name__)

MAX_MESSAGE = 2000
_PRI = re.compile(rb"^<(\d{1,3})>")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_RFC5424 = re.compile(r"^1 (\S+) (\S+) (\S+) (\S+) (\S+) (-|\[.*?\])\s?(.*)$", re.S)
_RFC3164 = re.compile(r"^(?:[A-Z][a-z]{2}\s+\d{1,2}\s\d\d:\d\d:\d\d)\s+(\S+)\s+(?:([\w./-]+?)(?:\[\d+\])?:\s*)?(.*)$", re.S)


def parse_syslog(data: bytes) -> Optional[Dict[str, Any]]:
    """Parse one datagram; returns None if it is not syslog at all."""
    match = _PRI.match(data)
    if not match:
        return None
    pri = int(match.group(1))
    if pri > 191:
        return None
    text = data[match.end():].decode("utf-8", errors="replace")
    result: Dict[str, Any] = {"facility": pri >> 3, "severity": pri & 7, "hostname": None, "app_name": None}
    five = _RFC5424.match(text)
    three = None if five else _RFC3164.match(text)
    if five:
        _, host, app, _, _, _, message = five.groups()
        result.update(hostname=None if host == "-" else host, app_name=None if app == "-" else app, message=message)
    elif three:
        host, app, message = three.groups()
        result.update(hostname=host, app_name=app, message=message)
    else:
        result["message"] = text
    result["message"] = _CONTROL.sub("", result["message"]).strip()[:MAX_MESSAGE]
    for key in ("hostname", "app_name"):
        if result[key]:
            result[key] = _CONTROL.sub("", result[key])[:255]
    return result


async def store_events(events: List[Dict[str, Any]]) -> int:
    """Insert parsed events, linking each to the node whose management IP sent it."""
    if not events:
        return 0
    from app.services.alerting import flush_new_alerts
    from app.services.logrules import evaluate_new_events

    async with db_manager.session() as db:
        ips = {event["source_ip"] for event in events}
        nodes = {str(ip): node_id for ip, node_id in (await db.execute(
            select(NetworkNode.management_ip, NetworkNode.id).where(NetworkNode.management_ip.in_(list(ips)))
        )).all()}
        for event in events:
            event["node_id"] = nodes.get(event["source_ip"])
            db.add(SyslogEvent(**event))
        await db.flush()
        try:
            async with db.begin_nested():
                await evaluate_new_events(db, events)
        except Exception:
            logger.exception("Log rule evaluation failed")  # never lose log messages because a rule misbehaved
    await flush_new_alerts(db)  # after the commit above: notify about alerts the rules raised
    return len(events)


class SyslogProtocol(asyncio.DatagramProtocol):
    """Queues datagrams; a writer task flushes them in batches so the socket never blocks on the DB."""

    def __init__(self, max_queue: int = 10000):
        self.queue: asyncio.Queue = asyncio.Queue(maxsize=max_queue)
        self.dropped = 0

    def datagram_received(self, data: bytes, addr) -> None:
        parsed = parse_syslog(data)
        if parsed is None:
            return
        parsed["source_ip"] = addr[0]
        parsed["received_at"] = datetime.now(timezone.utc)
        try:
            self.queue.put_nowait(parsed)
        except asyncio.QueueFull:
            self.dropped += 1  # shed load rather than grow without bound


async def _writer(protocol: SyslogProtocol, flush_seconds: float = 0.5) -> None:
    while True:
        batch = [await protocol.queue.get()]
        await asyncio.sleep(flush_seconds)
        while not protocol.queue.empty() and len(batch) < 500:
            batch.append(protocol.queue.get_nowait())
        try:
            await store_events(batch)
        except Exception:
            logger.exception("Could not store %d syslog events", len(batch))


class SyslogServer:
    def __init__(self, host: str, port: int):
        self.host, self.port = host, port
        self.protocol = SyslogProtocol()
        self._transport = None
        self._writer: Optional[asyncio.Task] = None

    async def start(self) -> int:
        loop = asyncio.get_running_loop()
        self._transport, _ = await loop.create_datagram_endpoint(lambda: self.protocol, local_addr=(self.host, self.port))
        self._writer = asyncio.create_task(_writer(self.protocol))
        return self._transport.get_extra_info("sockname")[1]

    async def stop(self) -> None:
        if self._transport:
            self._transport.close()
        if self._writer:
            self._writer.cancel()
