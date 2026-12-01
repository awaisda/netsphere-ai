# Operations guide

## Sizing (measured, see `backend/scripts/benchmark.py`)
Benchmark: 2,000 devices, fake SNMP agent (no network latency), PostgreSQL 16 on the same Windows laptop, 20-way concurrency.
Real devices will be slower than the fake agent: treat the polling figures as an *upper bound* for the platform's own overhead.

| Measurement | Result |
|---|---|
| Poll cycle, 2,000 devices | 15–16 s (about 130 devices/s per worker) |
| => one worker at a 60 s interval | roughly 7,000–8,000 devices (platform limit, not network limit) |
| Rows written per cycle | ~15,300 (7.7 per device) => ~22 million raw rows/day at 2,000 devices and 60 s |
| `GET /topology` (all 2,000 nodes) | ~350 ms (use `?limit=&offset=` for bigger estates) |
| `GET /topology/summary` | ~70 ms |
| `GET /monitoring/metrics` (one node) | ~50 ms (was 2.4 s whenever Prometheus was down) |
| `GET /monitoring/syslog` (20k rows) | ~55 ms; text search ~130 ms |
| 50 simultaneous summary requests | all 200 OK in ~1.4 s |

Re-run on your hardware: `python scripts/benchmark.py --nodes 2000 --cycles 3`.

### What this means
- **Up to ~500 devices:** one backend, one Celery worker, one PostgreSQL. Default settings.
- **500–5,000 devices:** add Celery workers (polling is split in chunks of `POLL_CHUNK_SIZE`=200, any worker can take any chunk), put
  PostgreSQL on SSD with 8+ GB RAM, keep `METRICS_RAW_RETENTION_DAYS` at 7 or lower, consider a 120–300 s poll interval.
- **Beyond ~5,000 devices:** raw samples (~6 GB/day at 2,000 devices) need TimescaleDB or native partitioning of `device_metrics`,
  a dedicated syslog collector, and Redis-backed WebSocket fan-out. These are *not built yet*.
- Not measured: real SNMP latency/timeouts, syslog at thousands of messages/second, multiple backend replicas, large AI conversations.

## Install (Docker Compose)
```
cd infrastructure
# create infrastructure/.env with at least: JWT_SECRET_KEY (32+ chars), ENCRYPTION_KEY, POSTGRES_PASSWORD,
# FIRST_SUPERUSER_PASSWORD, GRAFANA_ADMIN_PASSWORD (see backend/.env.example for every setting)
docker compose up -d
```
The backend refuses to start outside `APP_ENV=development` with default secrets. Docker images have not been built by the author
(no Docker on the dev machine); the CI `docker` job is the first real build: run it before trusting this section.

## Ports
| Port | Purpose |
|---|---|
| 3000/80 | Web UI |
| 8000 | API + MCP (`/mcp`) |
| udp/514 -> 5514 | Syslog receiver (only when `SYSLOG_ENABLED=true`; run one backend replica) |
| outbound udp/161, tcp/22 | SNMP polling, config backup (from worker/backend to devices) |

## Key settings
`JWT_SECRET_KEY`, `ENCRYPTION_KEY` (Fernet key material for device credentials, webhook URLs, config snapshots; **losing it makes stored
credentials unrecoverable**), `ALLOW_SELF_REGISTRATION` (off), `MAX_FAILED_LOGINS`/`LOCKOUT_MINUTES`, `OIDC_*` (SSO), `SYSLOG_*`,
`METRICS_RAW_RETENTION_DAYS`, `POLL_CHUNK_SIZE`, `WEBHOOK_ALLOW_PRIVATE`, `AI_PROVIDER`/`AI_API_KEY`.

## Backup and restore
```
pg_dump -Fc -h <host> -U netsphere netsphere > netsphere_$(date +%F).dump        # nightly
pg_restore -h <host> -U netsphere -d netsphere --clean --if-exists netsphere_<date>.dump
```
Back up `ENCRYPTION_KEY` and the JWT keys separately from the database dump (a dump without the key cannot decrypt credentials).
Test a restore before relying on it: this has not been rehearsed by the author.

## Upgrade
`alembic upgrade head` runs automatically when the backend container starts. Every migration has a downgrade; take a dump first.

## Security checklist before going live
- Put the UI/API behind HTTPS (Caddy/Traefik/nginx); the app sets security headers but does not terminate TLS.
- Create named admin accounts, enable MFA for every admin, keep `ALLOW_SELF_REGISTRATION=false`.
- Use SNMPv3 where devices support it; limit the polling source IP on the devices.
- Config backup does not verify SSH host keys yet: use it only on trusted management networks until that is added.
- Review the audit log (`/audit/logs`) and notification log regularly. The audit table is append-only at the database level.
- Not done: external penetration test, dependency scanning in CI beyond `pip-audit` runs by hand, SOC 2.
