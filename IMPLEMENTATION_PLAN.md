# NetSphere AI - Implementation Plan

Status as of 2026-11-25. ✅ done and verified end-to-end (live Postgres, browser, tests) ·
🟡 works with limits · ⬜ not started.

## Phase 1: Foundation & Infrastructure
- ✅ **API endpoints**: `/users/me/*` (profile, password, API keys), RBAC roles CRUD, `/auth/me/permissions`
- ✅ **Auth**: JWT access/refresh with per-session revocation, MFA (TOTP + single-use backup codes) enforced at login, API keys with expiry
- ✅ **Infrastructure configs**: Prometheus (+ postgres/redis exporters), Grafana, Alertmanager, Postgres init (extensions only)
- ✅ **Dockerfiles / compose**: backend (migrates on start), Celery worker + beat, nginx frontend with WebSocket proxy
- ✅ **Rate limiting**: Redis-backed, fails open with a 30s circuit breaker when Redis is down
- ✅ **Toast notifications**: wired to the store, auto-dismiss
- ✅ **Bootstrap**: idempotent seeding of roles, diagnostic checks, AI tool catalogue, first superuser (`FIRST_SUPERUSER_*`)

## Phase 2: Monitoring & Real-time
- ✅ **Prometheus integration**: HTTP metrics (route-template labels) + `netsphere_*` domain gauges used by the alert rules
- 🟡 **Alerting engine**: rule CRUD + evaluation (Celery beat every 5 min / automation job); needs device metrics to be ingested
- 🟡 **Grafana dashboards**: overview dashboard only; topology/IPAM/security dashboards ⬜
- ✅ **WebSocket**: `/api/v1/ws` (message-based auth), UI live indicator + cache invalidation + toasts
- 🟡 **Node Exporter**: optional `host-metrics` compose profile (Linux hosts)

## Phase 3: Background Jobs
- ✅ **Celery**: worker + beat in compose; every task delegates to the same service code the API uses
- ✅ **Inline fallback**: without a broker, runs execute as in-process background tasks (dev mode)
- ⬜ **Queue management**: priority queues, dead-letter handling

## Phase 4: Topology Visualization
- ✅ React Flow graph, node/connection CRUD, path finder
- ✅ Live status updates via WebSocket
- ⬜ Layout algorithm switcher (hierarchical / force / circular)

## Phase 5: AI Assistant
- ✅ Tool-calling loop for OpenAI and Anthropic (`AI_PROVIDER`, `AI_API_KEY`)
- ✅ Local mode (no API key): answers from live data using the same tools
- ✅ 16 tools, each gated by the user's role permission; tool usage shown in the chat UI
- ✅ Investigation agent: diagnostics return full reports; node health; agent guidance prompt
- ✅ Approval-gated actions (acknowledge alert, node status, security triage, run automation job) with approve/reject cards
- ✅ MCP server at `/mcp` (streamable HTTP, API-key/JWT auth, same permissions and approval queue)
- ⬜ Streaming responses; more action tools (IP allocation, config push)

## Phase 6: Diagnostics Engine
- ✅ Ping, traceroute, DNS, TCP port, HTTP, SNMP probe (async, per-check timeouts)
- ✅ Reports with severity/root cause/recommendation; run detail UI
- ✅ Connectivity test: BFS path over topology + live TCP/ICMP probe
- ⬜ Cross-run correlation / richer root-cause analysis

## Phase 7: Simulation Lab
- ✅ Topology definitions (validated JSON), deploy/destroy, impairments (latency, loss, bandwidth, partition)
- 🟡 Docker engine runs real containers when Docker is available, otherwise "simulated" mode
- 🟡 Mininet: recorded/simulated only; `mininet` compose profile provided

## Phase 8: Cloud Adapters
- ✅ Adapter interface, simulated adapter, sync + inventory UI
- 🟡 AWS/Azure/GCP adapters need their SDKs installed on the backend and server-side credentials

---

## Next steps (suggested order)
1. **Metric ingestion**: push SNMP/agent samples into `device_metrics` (or Prometheus) so health scores and alert rules have data.
2. ✅ **CI**: `.github/workflows/ci.yml` (backend lint + migrations up/down + pytest on Postgres; frontend lint + build; Docker image builds + compose validation).
3. **Audit logging**: `audit_logs` table and endpoint exist, but mutations don't write to it yet.
4. **AI**: approval-gated mutating tools, streaming replies.
5. **Production hardening**: RS256 keys from `keys/generate_keys.py`, secrets via Vault/env, `APP_ENV=production` (disables docs and dev `create_all`).

## Testing
- Backend: `cd backend && pytest` (unit tests always; integration tests need PostgreSQL at `TEST_DATABASE_URL`, default `postgresql+asyncpg://netsphere:netsphere@localhost:5432/netsphere_test`).
- Frontend: `cd frontend && npm run build && npm run lint`.
