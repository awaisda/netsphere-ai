"""Scale benchmark: N devices with SNMP polling, metric queries and API latency on a real PostgreSQL.

    python scripts/benchmark.py --nodes 2000 --cycles 3

Uses a fake SNMP agent (no network), so the numbers show the platform's own limits (DB, ORM, API),
not the speed of real devices. Creates/drops the database `netsphere_bench`.
"""
import argparse
import asyncio
import os
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.update({
    "DATABASE_URL": os.environ.get("BENCH_DATABASE_URL", "postgresql+asyncpg://netsphere:netsphere@localhost:5432/netsphere_bench"),
    "APP_ENV": "development", "RATE_LIMIT_ENABLED": "false", "BCRYPT_ROUNDS": "4", "AI_API_KEY": "",
    "JWT_SECRET_KEY": "bench-secret-key-that-is-long-enough-for-hs256-signing", "JWT_PRIVATE_KEY_PATH": "./nope.pem", "JWT_PUBLIC_KEY_PATH": "./nope.pem",
    "FIRST_SUPERUSER_EMAIL": "admin@example.com", "FIRST_SUPERUSER_USERNAME": "admin", "FIRST_SUPERUSER_PASSWORD": "Admin-Bench-Pass-123!",
    "CELERY_BROKER_URL": "redis://127.0.0.1:1/1",
})


class FastAgent:
    """Answers instantly like a healthy router with two interfaces."""

    counter = 0

    async def get(self, host, config, oids):
        return {"1.3.6.1.2.1.1.1.0": "bench", "1.3.6.1.2.1.1.3.0": 100, "1.3.6.1.2.1.1.5.0": host}

    async def walk(self, host, config, oid):
        FastAgent.counter += 1000
        tables = {
            "1.3.6.1.2.1.25.3.3.1.2": {"1.3.6.1.2.1.25.3.3.1.2.1": 30},
            "1.3.6.1.2.1.2.2.1.2": {"1.3.6.1.2.1.2.2.1.2.1": "eth0", "1.3.6.1.2.1.2.2.1.2.2": "eth1"},
            "1.3.6.1.2.1.2.2.1.8": {"1.3.6.1.2.1.2.2.1.8.1": 1, "1.3.6.1.2.1.2.2.1.8.2": 1},
            "1.3.6.1.2.1.31.1.1.1.6": {"1.3.6.1.2.1.31.1.1.1.6.1": FastAgent.counter, "1.3.6.1.2.1.31.1.1.1.6.2": FastAgent.counter},
            "1.3.6.1.2.1.31.1.1.1.10": {"1.3.6.1.2.1.31.1.1.1.10.1": FastAgent.counter, "1.3.6.1.2.1.31.1.1.1.10.2": FastAgent.counter},
        }
        return tables.get(oid, {})


def pct(values, p):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(len(ordered) * p))]


async def timed(label, coro_factory, repeat=5):
    samples = []
    for _ in range(repeat):
        start = time.perf_counter()
        await coro_factory()
        samples.append((time.perf_counter() - start) * 1000)
    print(f"  {label:<44} p50 {statistics.median(samples):8.1f} ms   max {max(samples):8.1f} ms")
    return statistics.median(samples)


async def main(nodes: int, cycles: int) -> None:
    import asyncpg
    from httpx import ASGITransport, AsyncClient
    from sqlalchemy import func, select, text

    url = os.environ["DATABASE_URL"].replace("+asyncpg", "").replace("postgresql://", "postgresql://")
    admin_url = url.rsplit("/", 1)[0] + "/postgres"
    conn = await asyncpg.connect(admin_url)
    await conn.execute("DROP DATABASE IF EXISTS netsphere_bench")
    await conn.execute("CREATE DATABASE netsphere_bench")
    await conn.close()

    from app.core.database import db_manager
    from app.core.seed import seed_all
    from app.main import app
    from app.models import DeviceMetric, NetworkNode, NodeStatusEnum, NodeTypeEnum, SyslogEvent
    from app.services.polling import set_snmp_config
    from app.tasks.polling import poll_all_nodes

    await db_manager.create_all()
    async with db_manager.session() as db:
        await seed_all(db)

    print(f"\n== Scale benchmark: {nodes} devices ==")
    start = time.perf_counter()
    async with db_manager.session() as db:
        batch = []
        for i in range(nodes):
            node = NetworkNode(name=f"bench-{i:05d}", node_type=NodeTypeEnum.ROUTER, management_ip=f"10.{(i >> 8) & 255}.{i & 255}.1",
                               status=NodeStatusEnum.UNKNOWN, vendor="MikroTik", labels=[], metadata_={})
            set_snmp_config(node, {"version": "2c", "community": "bench"})
            batch.append(node)
        db.add_all(batch)
    print(f"  inserted {nodes} nodes with encrypted credentials in {time.perf_counter() - start:.1f}s")

    agent = FastAgent()
    cycle_times = []
    for cycle in range(cycles):
        start = time.perf_counter()
        polled = await poll_all_nodes(client=agent, concurrency=20)
        cycle_times.append(time.perf_counter() - start)
        print(f"  poll cycle {cycle + 1}: {polled} devices in {cycle_times[-1]:.1f}s  ({polled / cycle_times[-1]:.0f} devices/s)")
    async with db_manager.session() as db:
        rows = await db.scalar(select(func.count()).select_from(DeviceMetric))
    per_cycle = rows / cycles
    print(f"  metric rows stored: {rows}  (~{per_cycle:.0f} per cycle, {per_cycle / nodes:.1f} per device)")
    sustainable = nodes / cycle_times[-1] * 60
    print(f"  => one worker keeps up with ~{sustainable:.0f} devices at a 60 s polling interval")

    async with db_manager.session() as db:  # synthetic syslog flood for the read path
        db.add_all([SyslogEvent(received_at=func.now(), source_ip="10.0.0.1", facility=1, severity=i % 8, message=f"message {i}") for i in range(20000)])

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test/api/v1") as client:
        token = (await client.post("/auth/login", data={"username": "admin", "password": "Admin-Bench-Pass-123!"})).json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        first_node = (await client.get("/topology", headers=headers)).json()["nodes"][0]["id"]
        print("  API latency (median of 5):")
        await timed("GET /topology (all nodes)", lambda: client.get("/topology", headers=headers))
        await timed("GET /topology/summary", lambda: client.get("/topology/summary", headers=headers))
        await timed("GET /monitoring/nodes/{id}/health", lambda: client.get(f"/monitoring/nodes/{first_node}/health", headers=headers))
        window = {"start": "2020-01-01T00:00:00Z", "end": "2100-01-01T00:00:00Z", "node_ids": first_node}
        await timed("GET /monitoring/metrics (one node)", lambda: client.get("/monitoring/metrics", params=window, headers=headers))
        await timed("GET /monitoring/syslog (20k rows, page 1)", lambda: client.get("/monitoring/syslog", headers=headers))
        await timed("GET /monitoring/syslog?q=message 19999", lambda: client.get("/monitoring/syslog", params={"q": "message 19999"}, headers=headers))
        await timed("GET /monitoring/incidents", lambda: client.get("/monitoring/incidents", headers=headers))
        await timed("GET /monitoring/alerts", lambda: client.get("/monitoring/alerts", headers=headers))
        print("  concurrency: 50 simultaneous summary requests")
        start = time.perf_counter()
        results = await asyncio.gather(*(client.get("/topology/summary", headers=headers) for _ in range(50)))
        print(f"  {sum(r.status_code == 200 for r in results)}/50 ok in {(time.perf_counter() - start) * 1000:.0f} ms")

    async with db_manager.session() as db:
        size = await db.scalar(text("SELECT pg_size_pretty(pg_total_relation_size('device_metrics'))"))
    print(f"  device_metrics size after {cycles} cycles: {size} (~{per_cycle * 1440:.0f} rows/day at 60 s polling)")
    await db_manager.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--nodes", type=int, default=2000)
    parser.add_argument("--cycles", type=int, default=3)
    args = parser.parse_args()
    asyncio.run(main(args.nodes, args.cycles))
