# Project status (2026-12-01)

Branches (local, not pushed by the assistant): `phase0-safety-foundation` → `phase1-collector` (contains everything below).
Backend: **94 tests passing, 82% coverage.** Frontend: `tsc -b` clean.

## Done and tested
| Area | What works | Evidence |
|---|---|---|
| Safety model | AI/MCP/API keys never approve; MFA-fresh human approver ≠ proposer; scopes everywhere; prompt-injection envelope; audit trail (append-only); WebSocket filtering | `docs/PHASE0_ACCEPTANCE.md` |
| SNMP collector | v2c/v3, generic MIBs (SNMPv2, IF-MIB, HOST-RESOURCES, LLDP), metrics → alerts → health, LLDP link discovery, 60 s beat, on-demand poll | `test_snmp_polling.py`, `test_monitoring_data.py` |
| Syslog | UDP receiver (RFC 3164/5424), node linking, search, retention, UI tab | `test_syslog.py` (real UDP) |
| Config backup | MikroTik + Cisco over SSH, encrypted snapshots, change detection, diff, nightly task, UI panel | `test_config_backup.py` |
| API fixes | 10+ real bugs found by the new tests (filters ignored, empty connections, self-links, full-body PATCH, …) | git log |

## Not done / NOT VERIFIED (be honest before a customer demo)
- Real devices: SNMP and SSH transports are tested with fakes and an unreachable host only. Needs a lab (containerlab, or a MikroTik CHR VM) before claims.
- Docker images and compose: never built here (no Docker on this machine).
- SSH host keys are not verified yet (marked `shortcut:` in `services/config_backup.py`).
- Subnet auto-discovery (sweep + sysDescr → create nodes): not built. Nodes are added by hand, then SNMP/LLDP enrich them.
- NetFlow, alert correlation, anomaly detection, AI root-cause analysis, multi-tenancy, SSO: Phase 3, not started.
- Syslog is stored and searchable but not yet fed to the AI assistant or to correlation.
- CI: workflow exists; it has not been run on GitHub (the owner pushes).
