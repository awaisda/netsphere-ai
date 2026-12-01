# Phase 0 — Acceptance report

Branch `phase0-safety-foundation` (P0-1 … P0-11), then `phase1-collector`. Full suite: **63 passed, 0 skipped**,
backend coverage **69%** (was 64%). Every claim below is backed by a test named in the last column.
Not pushed by the assistant; the repository owner pushes.

| ID | Requirement | Result | Test |
|---|---|---|---|
| P0-1 | AI/MCP/API keys can never approve; approval needs a human session with fresh MFA | Done | `test_approval_security.py` |
| P0-2 | Proposer can never approve their own action (AI actions and automation runs) | Done | `test_approval_security.py` |
| P0-3 | API-key scopes (`resource:action`) enforced on every route, MCP and AI tools; legacy keys read-only | Done | `test_scopes.py` (iterates the live route table) |
| P0-4 | Startup refuses default JWT/encryption secrets outside development | Done | `test_config_guard.py` |
| P0-5 | python-jose replaced by PyJWT, `aud` required; `pip-audit` clean | Done | `test_core.py`, CI venv audit |
| P0-6 | Prompt-injection hardening: untrusted-data envelope, sanitising, `target_ip` validation, no approve tool | Done | `test_prompt_injection.py` |
| P0-7 | Celery tasks safe across event loops (engine disposed per task) | Done | `test_task_runner.py` (fails without the fix) |
| P0-8 | Working cron scheduler, approval-gated scheduled jobs, beat entries | Done | `test_scheduler.py` |
| P0-9 | Audit trail for all mutations, AI proposals and logins; append-only DB trigger; `audit:read` required | Done | `test_audit.py` |
| P0-10 | WebSocket events filtered by receiver permissions (fail closed) | Done | `test_ws_filtering.py` |
| P0-11 | 20 missing FK indexes; DB tests skip cleanly without PostgreSQL | Done | `test_fk_indexes.py` |
| P0-12 | Push + CI green | **Open** — owner pushes; CI result not yet observed | — |

## Known limits (honest list)
- Audit write failure is logged, not fatal (`shortcut:` in `core/audit.py`). Make fail-closed if compliance requires it.
- WebSocket permissions are read at connect time; a role change applies on reconnect.
- Docker images / compose have never been built on this machine (no Docker) — NOT VERIFIED.
- The real SNMP transport has only been exercised against an unreachable host (timeout path) — NOT VERIFIED against
  real hardware or a simulator (`snmpsim` does not run on this Python).
- Pre-existing ruff style warnings remain in `app/`; CI checks only `E9,F63,F7,F82`.

## Bugs found and fixed on the way
Approval bypass via API key; scope-less API keys; open `/audit/logs`; Celery second-task failure; scheduler that never
executed runs; every WebSocket event sent to every client; alert rules firing on stale samples with another node's value;
`PATCH /monitoring/rules/{id}` requiring the full body.
