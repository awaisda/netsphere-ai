# What is in NetSphere AI (and what is not)

Legend: **Built+tested** = automated tests pass. **Built, not verified** = code exists, never exercised against the real thing.
**Not built** = not in the product. Backend: 160 tests, 84% coverage. Frontend: 7 tests.

## Modules that exist
| Module | Status | What it does | Where |
|---|---|---|---|
| Authentication | Built+tested | Login, MFA (TOTP + backup codes), lockout, refresh-token rotation + replay detection, sessions, API keys with scopes, self-registration off by default | Settings, `/auth/*` |
| SSO (OIDC) | Built+tested vs simulated IdP | Sign in via Entra/Okta/Keycloak/Google style providers; ID token fully verified; SSO session is not an MFA session | Login page |
| Users, roles, customers | Built+tested | RBAC (resource:action), seeded roles, customer tenants + customer logins | Settings → Customers (staff) |
| Multi-tenancy | Built+tested (MVP) | Customer users see only their own devices, links, metrics, syslog, configs, alerts, reports. One central filter + explicit scoping for raw SQL | all pages |
| Topology | Built+tested | Devices, links, map, path finding, paging for large estates | Topology |
| Discovery | Built+tested (fake devices) | SNMP sweep of a private /22, LLDP link discovery | Topology → Discover |
| SNMP collector | Built+tested (fake devices) | v2c/v3; generic MIBs plus Cisco and net-snmp fallbacks; CPU, memory, uptime, interface state, traffic, utilisation %, error rate; 32/64-bit counter maths | Topology → device |
| Monitoring | Built+tested | Alert rules, alerts, health score, metrics charts, hourly rollups for long ranges | Monitoring |
| Syslog | Built+tested (real UDP) | UDP receiver, search, retention, **pattern rules that raise alerts** | Monitoring → Syslog |
| Anomaly detection | Built+tested | Statistical (EWMA/z-score) "unusual for this device" alerts | Monitoring → Alerts |
| Incidents | Built+tested | Related alerts grouped by topology, suggested root cause | Monitoring → Incidents |
| Notifications | Built+tested | Slack/webhook alerts, severity filter, retries, delivery log, SSRF-guarded | Monitoring → Alerting |
| Maintenance windows | Built+tested | Silence alerts during planned work | Monitoring → Alerting |
| Service report | Built+tested | Availability, busiest/least available, alert stats, config changes; printable | Monitoring → Report |
| Config backup | Built+tested (real SSH protocol, in-process server) | MikroTik + Cisco over SSH, encrypted snapshots, change detection, diff, host-key pinning | Topology → device |
| IPAM | Built+tested | Networks, subnets, addresses, utilisation, CIDR calculator | IPAM |
| Security module | Built+tested (CRUD only) | Detection rules, security events/alerts triage. **No event ingestion engine** | Security |
| Diagnostics | Built+tested | Ping, traceroute, DNS, port, HTTP, SNMP probe checks and reports | Diagnostics |
| Automation | Built+tested | Jobs (5 types), cron scheduler, approval workflow, runs | Automation |
| AI assistant | Built+tested (local mode + scripted LLM) | Chat with tools over live data; root-cause investigation; **proposes** changes only | AI Assistant |
| MCP server | Built+tested | Same tools for Claude/Cursor/etc., same permissions and approval rules | `/mcp` |
| Approvals | Built+tested | Only a different MFA-verified human approves; optional chat-only self-approval (off by default) | AI Assistant, Automation |
| Audit trail | Built+tested | Every change, login and AI proposal; append-only at the database | `/audit/logs` |
| Cloud inventory | Built+tested (simulated) | AWS/Azure/GCP inventory model; live adapters need optional SDKs | Cloud |
| Simulation lab | Built+tested (simulated) | Lab topologies and impairments (no real Mininet run here) | Simulation |
| Onboarding | Built+tested | First-run checklist computed from real data | Dashboard |
| Platform metrics | Built+tested | Prometheus endpoint, Grafana/Alertmanager configs | `/metrics` |

## Not built
- **NetFlow/sFlow/IPFIX** top talkers; **SNMP trap receiver**; **BGP/OSPF state** monitoring; optics/PoE/environment sensors.
- **More config-backup vendors** (Juniper, Fortinet, Huawei, Ubiquiti…); config *restore/push* (deliberately: AI never changes devices).
- **ML prediction / capacity forecasting**; **digital twin / pre-change verification** (Batfish).
- **Tenant-aware IPAM/security/cloud/automation** (denied to customers instead); per-tenant branding, quotas, billing.
- **High availability** (multi-replica backend with Redis WebSockets, DB replica, TimescaleDB partitioning), **mobile app**, **i18n**.
- **Commercial layer:** licence, pricing/packaging, demo instance, privacy policy/DPA, support process.

## Not verified (read before a customer demo)
- No real router/switch has been polled or backed up; protocols are tested with fakes and, for SSH, an in-process server.
- Docker images and compose were never built on the author's machine; GitHub CI is the first real build.
- No real LLM, real identity provider, or external penetration test was used.
