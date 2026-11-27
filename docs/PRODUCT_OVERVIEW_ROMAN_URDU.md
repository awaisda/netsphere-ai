# NetSphere AI — Mukammal Product Overview (Roman Urdu)

## 1. Ye product kya hai?

NetSphere AI aik platform hai jis se kisi company ka **poora network aik hi jagah se manage** hota hai:
routers, switches, servers, cloud, IP addresses, alerts aur security. Saath mein aik **AI agent** hai
jis se aap aam zubaan mein baat kar sakte hain, jaise "router-1 kyun down hai?" ya "web-01 ko maintenance mein daal do".

**Rozmarra (daily life) mein istemal:**
- Subah IT team dashboard kholti hai aur dekhti hai kaunsa device down hai aur kaunse alerts aaye.
- Naya server lagana ho to IPAM se khaali IP mil jaati hai, IP conflict nahi hota.
- Internet slow ho to Diagnostics chalate hain: ping, DNS, port aur traceroute khud chalte hain aur report banti hai.
- Risky change se pehle Simulation Lab mein test karte hain, phir Automation se approval le kar chalate hain.
- Cloud (AWS, Azure, GCP) ke resources bhi isi inventory mein nazar aate hain.
- AI se poochte hain, woh khud investigate karta hai aur fix propose karta hai; insaan approve karta hai.

## 2. Modules aur woh kaise kaam karte hain

| Module | Kya karta hai | Kaise kaam karta hai |
|---|---|---|
| Auth / RBAC | Login, MFA, API keys, roles | JWT tokens, har session ka hisaab, TOTP se 2-step verification |
| Topology | Devices aur links ka naqsha | React Flow graph, BFS algorithm se path |
| IPAM | Networks, subnets, IP allocation | Postgres ki CIDR/INET types, overlap check |
| Monitoring | Alert rules, metrics, health score | Prometheus + DB, Celery har 5 minute mein rules check karta hai |
| Security | Security events, alerts, detection rules | Events store, alert triage |
| Diagnostics | Ping, DNS, TCP, HTTP, SNMP, traceroute | Async checks, aakhir mein report (root cause + recommendation) |
| Automation | Scheduled jobs + approval workflow | Doosra admin approve karta hai, phir Celery chalata hai |
| Simulation | Lab topology deploy, latency/loss inject | Docker containers, Docker na ho to simulated mode |
| Cloud | AWS/Azure/GCP inventory sync | Adapter pattern |
| AI Agent | Investigation + changes propose karna | LLM tool-calling (OpenAI/Anthropic), key na ho to local mode |
| Approval queue | AI ke proposed changes | Insaan Approve/Reject karta hai, permission check hoti hai |
| MCP server | Claude/VS Code/Cursor ko NetSphere se jorna | `/mcp` par streamable HTTP, API key se login |
| Real-time | Live updates | WebSocket |

**Tech stack:**
- **Backend:** Python, FastAPI, SQLAlchemy (async), PostgreSQL, Redis, Celery, Alembic, MCP SDK
- **Frontend:** React 19, TypeScript, Vite, TanStack Query, Tailwind, React Flow, Recharts
- **Infrastructure:** Docker Compose, Nginx, Prometheus, Grafana, Alertmanager, GitHub Actions CI

## 3. Ye kis ke liye hai (target users)

- **Network engineers aur NOC teams:** rozana monitoring aur troubleshooting.
- **Mid-size companies** jin ka IT budget bara nahi: banks ki branches, hospitals, universities, factories.
- **ISPs, telecom aur data centers.**
- **MSPs (Managed Service Providers):** jo kai clients ke network sambhalte hain. Multi-tenant banne ke baad ye sab se bara market hoga.
- **Security analysts aur cloud/DevOps teams.**

## 4. Market mein competitors aur un se muqabla

| Competitor | Qism | Un ki taqat | Hamari taqat |
|---|---|---|---|
| **NetBox** | Open source, "source of truth" + IPAM | De facto standard, bara plugin ecosystem, ab NetBox Copilot (AI) aur MCP server bhi | NetBox sirf data rakhta hai; monitoring/diagnostics nahi. Hamare paas sab aik jagah |
| **Nautobot** | NetBox ka fork, automation focus | GraphQL, Git integration, plugins, approvals | Hamare paas AI agent aur diagnostics built-in |
| **LibreNMS / Zabbix** | Open source monitoring | SNMP auto-discovery, hazaron device templates | Un mein IPAM, AI ya simulation nahi |
| **Juniper Marvis (HPE)** | Commercial AIOps | Self-driving network, khud fix karta hai | Sirf Juniper hardware par, mehnga. Hum vendor-neutral aur saste |
| **Selector AI** | Commercial AIOps | ML se telemetry correlate kar ke root cause | Hum open, self-hosted, poora platform aik saath |

**Hamari USP:** inventory + monitoring + diagnostics + automation + simulation + AI agent + MCP, sab **aik
open, vendor-neutral platform** mein, aur har AI change insaan ki approval se.

**Hamari kamiyan (jo un ke paas hain):**
1. **Auto-discovery nahi:** devices haath se add karne parte hain (LibreNMS SNMP/LLDP se khud dhoond leta hai).
2. **Asli metric ingestion nahi:** SNMP polling, NetFlow, syslog abhi nahi aate.
3. **Config management nahi:** device configs ka backup/diff/push nahi.
4. **Plugin ecosystem aur GraphQL nahi.**
5. **Multi-tenancy nahi:** MSPs ko bechne ke liye zaroori.

## 5. Ab tak kya ban chuka hai (status)

- ~35 backend bugs fix (login crash, password hashing, migrations, permissions, IP serialization waghaira).
- Saare placeholder modules asli logic se jore: diagnostics, automation, simulation, cloud, AI.
- Frontend ke ~20 khaali buttons asli forms se jore; bundle 1.36 MB se 577 KB.
- Docker/compose theek, Prometheus ke liye domain metrics.
- **AI agent:** investigation karta hai, 4 action tools (alert acknowledge, node maintenance, security triage, automation job), sab approval ke baad.
- **Permissions:** har tool user ke role ke hisaab se.
- **MCP server:** Claude/VS Code/Cursor jor sakte hain.
- **CI:** GitHub Actions; 27 tests pass.

## 6. Market-level product banane ka roadmap

**Phase A — Core data (1-2 mahine)**
- SNMP/LLDP/CDP se auto-discovery: naqsha khud bane.
- Metrics ingestion: SNMP polling, gNMI, NetFlow; TimescaleDB ya VictoriaMetrics.
- Syslog collection taake security events asli hon.
- Har change ka audit log.

**Phase B — AI ko sab se aage le jana (yahan hum competitors se upar ja sakte hain)**
- Agent ka pehla hissa ban chuka hai (investigation + approval-gated actions + MCP).
- Agla: "change se pehle simulate karo" — AI pehle lab mein test kare, phir production.
- Anomaly detection: bina threshold rules ke ML se garbar pakarna.
- Streaming jawab aur zyada action tools (IP allocation, config push).

**Phase C — Scale aur enterprise**
- Multi-tenancy (har customer ka data alag), SSO (SAML/OIDC: Azure AD, Okta).
- Kubernetes (Helm) par horizontal scaling, zyada Celery workers, Redis pub/sub se WebSocket.
- Distributed collectors: har site par chhota agent jo central server ko data bheje.
- Config backup/diff, compliance reports (PCI, ISO), plugin SDK.
- Security hardening: RS256 keys, Vault, penetration test.

**Phase D — Business**
- **Open-core:** core free, enterprise features (SSO, multi-tenant, advanced AI) paid — NetBox Labs ki tarah.
- **SaaS:** per-device pricing, jaise $1-3 per device per mahina.
- **Pehla market:** MSPs aur mid-size companies, kyun ke Juniper/Cisco ka AIOps un ke liye mehnga hai.

## 7. Ye hamare liye kaise faidemand hai

1. **Kam kharch, zyada kaam:** aik customer ko 4-5 alag tools (NetBox + Zabbix + Grafana + AI tool) ki jagah aik platform milta hai. Yahi hamari sales pitch hai.
2. **Waqt ki bachat:** network engineer ka troubleshooting ghanton se minuton mein; AI khud diagnostics chala kar root cause bata deta hai.
3. **Mehfooz AI:** har AI change insaan approve karta hai aur role ke hisaab se hota hai. Enterprise customers ka sab se bara dar ("AI ghalat kaam kar dega") isi se door hota hai.
4. **Vendor-neutral:** Cisco, Juniper, cloud sab ke saath chalta hai, is liye market bara hai.
5. **MCP = naya distribution channel:** jo log Claude ya Copilot use karte hain woh direct NetSphere use kar sakte hain. Ye abhi naya trend hai aur hum shuru mein hain.
6. **Recurring revenue:** SaaS/per-device model se har mahine aamdani; MSPs ke zariye aik customer kai clients laata hai.
7. **Open-source se marketing:** free core version se community aur trust banta hai, phir paid features bikti hain.

## Sources
- https://kestra.io/resources/infrastructure/netbox-alternatives
- https://networktocode.com/nautobot/
- https://www.itential.com/resource/guide/network-source-of-truth-platforms/
- https://netboxlabs.com/blog/netbox-copilot-now-generally-available/
- https://netboxlabs.com/blog/netbox-mcp-emerging-netbox-ai-ecosystem/
- https://www.networkworld.com/article/4130122/netbox-labs-ships-ai-copilot-designed-for-network-engineers-not-developers.html
- https://gblogs.cisco.com/ch-tech/network-mcp-docker-suite/
- https://www.juniper.net/us/en/research-topics/what-is-ai-for-networking.html/1000.html
- https://siliconangle.com/2025/08/26/hpe-juniper-rolls-agentic-ai-simplify-operations-improve-user-experience/
- https://techfieldday.com/appearance/selector-ai-presents-at-ai-field-day-8/
- https://industrialmonitordirect.com/blogs/knowledgebase/zabbix-vs-librenms-network-monitoring-system-comparison
