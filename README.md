# NetSphere AI

Network operations platform: topology, IPAM, monitoring/alerting, security, diagnostics,
automation with approvals, a simulation lab, cloud inventory and an AI assistant.

**What it does for an MSP/ISP:** discovers devices (SNMP sweep, LLDP), polls metrics, receives syslog, backs up and diffs
configs (MikroTik, Cisco), raises alerts (rules + statistical anomalies) grouped into incidents with a suggested root cause,
notifies Slack/webhooks, pauses alerts during maintenance, produces customer service reports, isolates customers (tenants),
and lets an AI assistant investigate and *propose* fixes that only a different MFA-verified human can approve.
See `docs/STATUS.md` (what is done and not verified), `docs/OPERATIONS.md` (sizing from measurements, install, backup),
`docs/MARKET_READINESS.md` (scorecard), `docs/MODULES.md` (every module: built, not verified, not built).

- `backend/` FastAPI + SQLAlchemy (async, PostgreSQL) + Celery
- `frontend/` React 19 + Vite + TanStack Query
- `infrastructure/` docker compose, Prometheus, Grafana, Alertmanager

## Run with Docker

```bash
cd infrastructure
cp .env.example .env      # set JWT_SECRET_KEY, GRAFANA_ADMIN_PASSWORD, FIRST_SUPERUSER_PASSWORD
docker compose up -d --build
```

Open http://localhost:3000 and sign in with `FIRST_SUPERUSER_USERNAME` / `FIRST_SUPERUSER_PASSWORD`.
API docs: http://localhost:8000/docs · Grafana: http://localhost:3001 · Prometheus: http://localhost:9090

## Run locally (without Docker)

Needs PostgreSQL 15+ (Redis optional: without it, background work runs in-process and rate limiting is off).

```bash
# backend
cd backend
pip install -e ".[dev]"
cp .env.example .env        # set DATABASE_URL, JWT_SECRET_KEY, FIRST_SUPERUSER_*
alembic upgrade head
uvicorn app.main:app --port 8000

# frontend (proxies /api and the WebSocket to :8000)
cd frontend
npm install
npm run dev                 # http://localhost:3000
```

Optional: `celery -A app.core.celery_app worker -l info` and `... beat -l info` when Redis is running.

## AI assistant

Without `AI_API_KEY` the assistant runs in local mode (answers from live data via its tools).
Set `AI_PROVIDER=anthropic` (or `openai`), `AI_MODEL` and `AI_API_KEY` to use an LLM.

### Agent actions and approvals

The assistant investigates with read tools (topology, alerts, node health, diagnostics) and can
propose changes: `acknowledge_alert`, `set_node_status`, `update_security_alert`, `run_automation_job`.
Proposals never run directly. They appear as approval cards in the chat (and in the queue on the
Assistant page), and only a user with the matching permission can approve them. Every tool is
limited to what the signed-in user's role allows.

## MCP server (use NetSphere from Claude, VS Code, Cursor, ...)

The backend serves the same tools over MCP (streamable HTTP) at `http://<host>:8000/mcp`.
Create an API key in **Settings → API Keys**, then point your client at the endpoint with the key
in an `X-API-Key` header (or `Authorization: Bearer <key>`). Example for Claude Code:

```bash
claude mcp add --transport http netsphere http://localhost:8000/mcp --header "X-API-Key: nsk_..."
```

The key acts with its owner's permissions, and state-changing tools only create approval requests.
Disable with `MCP_ENABLED=false`.

## Tests

```bash
cd backend && pytest        # integration tests need PostgreSQL (TEST_DATABASE_URL)
cd frontend && npm run build && npm run lint
```

See `IMPLEMENTATION_PLAN.md` for status and next steps.
