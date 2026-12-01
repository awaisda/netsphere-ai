# Market-readiness scorecard (2026-12-01)

Scored by the engineer who built it, against one question: **could a small MSP/ISP (50–500 devices) pay for this and run
it in production?** Scores are judgements, not measurements; the evidence column says what supports each one.
The competitors referred to (Juniper Marvis, Selector AI) were never tested by us; comparisons are from public marketing only (NOT VERIFIED).

| # | Dimension | Score /10 | Evidence | What holds it back |
|---|---|---|---|---|
| 1 | Core monitoring (devices, metrics, alerts, syslog, config backup) | **7** | SNMP v2c/v3, IF/HOST-RESOURCES/LLDP, syslog, MikroTik+Cisco backup, rules + anomaly alerts, 143 backend tests | Only fake devices and an unreachable host exercised; generic MIBs only (no vendor profiles, traps, NetFlow, BGP, optics/PoE) |
| 2 | Differentiator: AI assistant + MCP + safe approvals + root-cause | **8** | Approval model attacked by regression tests (key/MCP/self/replay/injection); RCA tools cite evidence; configs never reach the LLM | Never run against a real LLM in this repo; answer quality unmeasured |
| 3 | Security | **8** | Encrypted credentials, scopes, MFA step-up, lockout, token rotation+replay, append-only audit, SSRF guard, tenant fence, startup refuses default secrets | No external pen test; SSH host keys unverified; no SOC 2; OIDC only vs simulator |
| 4 | MSP features (multi-tenant, reports, notifications, maintenance, SSO) | **6** | Tenant isolation in one ORM hook + tests; service report; Slack/webhook; maintenance windows | Tenancy MVP (IPAM/security/cloud denied to tenants, no tenant UI, no per-tenant branding/limits, no billing) |
| 5 | Scalability | **6** | Measured: ~130 devices/s/worker platform overhead, sharded polling, hourly rollups, raw retention, paging | ~6 GB/day raw at 2k devices with plain Postgres; no partitioning/Timescale; single syslog receiver; WebSocket in-process; real SNMP latency unmeasured; no HA |
| 6 | Reliability and operations | **4** | Reversible migrations, health endpoint, ops guide, backup procedure written | Docker images never built; CI never run; restore never rehearsed; no HA, no upgrade rehearsal, no alerting about the platform itself |
| 7 | Product UX and onboarding | **6** | Full React UI for every feature, discovery wizard-lite, 7 frontend tests, screenshots reviewed | No guided first-run, no user testing, no mobile/i18n, topology layout rough |
| 8 | Engineering quality | **8** | 143 backend tests / 84% coverage, CI defined, typed frontend builds, bugs found by tests were fixed (20+) | No end-to-end/browser tests, no load test with real devices, pre-existing lint noise |
| 9 | Go-to-market readiness | **3** | README, ops guide, status docs | **No license chosen**, no pricing/packaging, no demo environment, no customer, no support process, no legal (privacy/DPA) |

## Overall

| View | Score |
|---|---|
| Simple average of the nine rows | **6.0 / 10** |
| As an engineering prototype / pilot | **7.5 / 10** |
| As a product a stranger could buy and run today | **~5 / 10** |

**Verdict:** ready for a *supervised pilot with one or two friendly small MSPs* on a lab-validated install; not ready for open sale.
The code is the strong part (safety model, tests, data pipeline); what is missing is mostly outside the code: real-device validation,
a built-and-rehearsed deployment, and the commercial basics.

## The shortest path from 6 to 8 (in order)
1. **Lab validation (biggest risk):** run containerlab or a MikroTik CHR + a Cisco lab image; fix whatever the real devices break
   (expect SNMP quirks, interface naming, config-export differences). Add vendor profiles for the top 3 devices your first customers own.
2. **Build and rehearse deployment:** push, get CI green (it builds both images), do a clean-VM install from `docs/OPERATIONS.md`,
   rehearse backup/restore and one upgrade.
3. **Pilot with one MSP** (10–50 devices) for 4 weeks; track what they actually look at; cut the rest.
4. **Commercial basics:** choose a licence (open-core is the plan), pricing per device, a demo instance, privacy policy.
5. **Scale hardening only when a customer needs it:** TimescaleDB for `device_metrics`, Redis pub/sub for WebSockets, syslog collector split-out.
6. **Close known gaps:** SSH host-key pinning, tenant management UI, log-pattern alert rules, SNMP trap receiver, NetFlow top-talkers.

## Creative/productive additions made in this round (and why they matter commercially)
- **Slack/webhook alerts + maintenance windows:** an alert nobody sees is worthless; planned work must not page anyone.
- **Customer service report:** the artefact an MSP actually sends to justify its invoice.
- **Incidents with suggested root cause + AI investigation:** reduces the 3 a.m. "which of these 40 alerts is the cause" problem.
- **Statistical anomaly alerts:** catches "unusual for this device" without hand-tuned thresholds, and is explainable.
- **Measured scale work:** the benchmark found and fixed three real defects (lost first-cycle data, 2.4 s metric queries, unbounded raw growth).
