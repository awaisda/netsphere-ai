# Project status (2026-12-01)

Latest round (branch `phase4-market`): Slack/webhook alerts, maintenance windows, service report, hourly rollups + retention, sharded polling, benchmark. See `docs/MARKET_READINESS.md` for the scorecard and `docs/OPERATIONS.md` for measured sizing.

Local branches, not pushed by the assistant (the owner pushes): `phase0-safety-foundation` → `phase1-collector` → `phase3-intelligence`
(the last one contains everything below).
Backend: **143 tests passing, 84% coverage.** Frontend: `tsc -b` clean, 7 Vitest tests pass, production build OK.

## Done and tested
| Area | What works | Evidence |
|---|---|---|
| Safety model | AI/MCP/API keys never approve; MFA-fresh human approver ≠ proposer; scopes everywhere; prompt-injection envelope; append-only audit trail; WebSocket filtering | `docs/PHASE0_ACCEPTANCE.md` |
| Auth hardening | Lockout (5 tries / 15 min, also for MFA codes), refresh-token rotation with replay detection, self-registration off by default | `test_auth_hardening.py` |
| SSO | OpenID Connect sign-in, ID-token fully verified, SSO session is not an MFA session | `test_sso.py` (simulated IdP) |
| Discovery | SNMP sweep of a private /22 adds new devices with credentials ready | `test_discovery.py` |
| SNMP collector | v2c/v3, generic MIBs, metrics → alerts → health, LLDP links, 60 s beat | `test_snmp_polling.py`, `test_monitoring_data.py` |
| Syslog | UDP receiver (RFC 3164/5424), node linking, search, retention, UI tab | `test_syslog.py` (real UDP) |
| Config backup | MikroTik + Cisco over SSH, encrypted snapshots, change detection, diff, nightly task, UI panel | `test_config_backup.py` |
| Correlation | Open alerts grouped into incidents by topology, suggested root cause, UI tab | `test_correlation.py` |
| Anomaly detection | EWMA/z-score on cpu, memory, interface rates; alert + auto-resolve | `test_anomaly.py` |
| AI root cause | `investigate_node`, `get_incidents`, `search_syslog` tools (configs never reach the LLM) | `test_rca_tools.py` |
| Multi-tenancy (MVP) | Tenant users see only their own devices and data; enforced centrally in one ORM hook | `test_tenancy.py` |
| Self-approval | Optional org setting, off by default, chat-only, fresh MFA, audited | `test_self_approval.py` |
| API fixes | 15+ real bugs found by the new tests (ignored filters, empty connections, self-links, full-body PATCH, lost headers, …) | git log |

## Not done / NOT VERIFIED (be honest before a customer demo)
- **Real devices:** SNMP and SSH transports are tested with fakes and an unreachable host only. Needs a lab (containerlab, or a MikroTik CHR VM).
- **Real identity provider:** OIDC tested only against a simulated IdP.
- **Docker images and compose:** never built here (no Docker on this machine). CI will do it on GitHub.
- **GitHub CI:** the workflow exists (backend, frontend with tests, docker) but has never run; the owner pushes.
- **SSH host keys** are not verified yet (`shortcut:` in `services/config_backup.py`).
- **Tenancy scope:** only devices and their data (links, metrics, syslog, configs, alerts) are tenant-scoped. IPAM, security,
  cloud, automation, diagnostics are denied to tenant users, not filtered. Tenant users get no real-time WebSocket events.
  No tenant-management UI yet (API only: `POST/GET /users/tenants`, `tenant_id` on user creation).
- **Not built (by design, per the plan):** NetFlow, ML/predictive analytics, BGP analytics, digital twin / Batfish, mobile app, HA deployment.
- Syslog is searchable and used by the AI, but does not yet raise alerts by itself (no log-pattern rules).
- Pre-existing ruff style warnings remain in `app/`; CI checks only `E9,F63,F7,F82` (passes).
