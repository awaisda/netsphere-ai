# NetSphere AI — Architecture Document

## 1. System Overview

NetSphere AI is a modular, production-oriented platform for intelligent cloud network management, monitoring, security analysis, troubleshooting, and infrastructure automation. The system combines cloud networking, network engineering, security, automation, monitoring, AI-powered troubleshooting, topology visualization, and Infrastructure as Code.

## 2. High-Level Architecture

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                            NetSphere AI Platform                            │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                             │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐   │
│  │   Frontend   │  │   Backend    │  │  Monitoring  │  │   Security   │   │
│  │  (Next.js)   │◄─►│  (FastAPI)   │◄─►│  (Prometheus │  │   Engine     │   │
│  │              │  │              │  │   + Grafana) │  │              │   │
│  └──────────────┘  └──────┬───────┘  └──────────────┘  └──────────────┘   │
│                           │                                                │
│        ┌──────────────────┼──────────────────┐                            │
│        ▼                  ▼                  ▼                            │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐                    │
│  │   Network    │  │     AI       │  │  Automation  │                    │
│  │  Topology    │  │  Assistant   │  │   Engine     │                    │
│  │  Service     │  │  (LLM +      │  │              │                    │
│  │              │  │   Tools)     │  │              │                    │
│  └──────────────┘  └──────────────┘  └──────────────┘                    │
│        ▲                  ▲                  ▲                            │
│        │                  │                  │                            │
│  ┌─────┴─────┐    ┌───────┴───────┐  ┌───────┴───────┐                  │
│  │Simulation │    │  Cloud        │  │  Database     │                  │
│  │  Engine   │    │  Adapters     │  │  (PostgreSQL  │                  │
│  │(Docker/   │    │  (AWS Sim,    │  │   + Redis)    │                  │
│  │ Mininet)  │    │   Real AWS)   │  │               │                  │
│  └───────────┘    └───────────────┘  └───────────────┘                  │
│                                                                             │
└─────────────────────────────────────────────────────────────────────────────┘
```

## 3. Module Architecture

### 3.1 Frontend Module (`frontend/`)
- **Technology**: Next.js 14+, TypeScript, Tailwind CSS
- **Key Libraries**: React Flow (topology), Recharts (metrics), React Query (data fetching)
- **Components**: Dashboard, Topology Editor, IPAM Manager, Monitoring Views, Security Console, AI Chat, Automation Panel, Simulation Lab

### 3.2 Backend API Module (`backend/`)
- **Technology**: Python 3.11+, FastAPI, Pydantic v2, SQLAlchemy 2.0
- **Authentication**: JWT with RS256, RBAC
- **API Style**: RESTful with OpenAPI 3.1 documentation
- **Real-time**: WebSocket support for live metrics and alerts

### 3.3 Network Topology Service
- **Responsibility**: Graph-based network representation, CRUD for nodes/edges, path computation, status propagation
- **Storage**: PostgreSQL (adjacency lists), Redis (cached computations)
- **Algorithms**: Dijkstra (shortest path), BFS (reachability), Topological sort (dependency order)

### 3.4 IPAM Service
- **Responsibility**: CIDR management, subnet allocation, IP tracking, conflict detection
- **Features**: IPv4/IPv6, hierarchical subnets, reservations, utilization metrics
- **Algorithms**: Binary trie for prefix matching, interval trees for overlap detection

### 3.5 Monitoring Service
- **Responsibility**: Metrics collection, aggregation, alerting, retention
- **Integration**: Prometheus (scraping), Node Exporter (host metrics), Custom collectors (network devices)
- **Storage**: PostgreSQL (metadata), Prometheus TSDB (metrics), Redis (recent values)

### 3.6 Security Engine
- **Responsibility**: Log analysis, threat detection, alert generation
- **Detection Methods**: 
  - Rule-based (Sigma-inspired rules, YARA-like patterns)
  - ML-based (Isolation Forest for anomaly detection)
- **Data Sources**: Firewall logs, flow logs, authentication logs, DNS logs

### 3.7 Cloud Adapter Architecture
- **Interface**: `CloudProvider` abstract base class
- **Implementations**: `AWSSimulatedAdapter`, `AWSRealAdapter` (future), `AzureAdapter` (future), `GCPAdapter` (future)
- **Resources**: VPC, Subnet, RouteTable, IGW, NAT, SecurityGroup, Instance
- **Safety**: Dry-run by default, explicit approval for mutations

### 3.8 Troubleshooting Engine
- **Responsibility**: Diagnostic check execution, root cause analysis, report generation
- **Checks**: IP config, subnet compatibility, routing, DNS, firewall, port, TCP, packet loss, latency
- **Output**: Structured diagnostic report with evidence, severity, confidence

### 3.9 AI Network Assistant
- **Architecture**: Tool-calling LLM with structured outputs
- **Tools**: Topology query, route table lookup, firewall inspection, log search, connectivity test, IPAM query
- **Safety**: Read-only tools by default, mutation tools require human approval
- **Context**: Conversation history + relevant network state

### 3.10 Automation Engine
- **Responsibility**: Job scheduling, approval workflows, dry-run execution, audit trail
- **Jobs**: Diagnostics, config validation, alert generation, connectivity tests, report generation
- **Workflow**: Submit → Validate → Approve (if required) → Execute (dry-run) → Confirm → Execute (live) → Audit

### 3.11 Simulation Lab
- **Technology**: Docker Compose (container networking), Mininet (SDN/routing simulation)
- **Capabilities**: Multi-router topologies, subnet segmentation, routing protocols, firewall simulation, impairment injection (loss, latency, bandwidth)
- **Isolation**: Network namespaces, no host network access

### 3.12 Database Layer
- **Primary**: PostgreSQL 15+ (relational data, ACID)
- **Cache/Session**: Redis 7+ (caching, pub/sub, rate limiting, WebSocket state)
- **Time-series**: Prometheus TSDB (metrics)

## 4. Data Flow

### 4.1 Topology Visualization Flow
```
User Action → Frontend → Backend API → Topology Service → PostgreSQL
                                                      ↓
                                              Redis Cache ← Computed Paths
                                                      ↓
                                              Frontend ← WebSocket/REST → React Flow Render
```

### 4.2 Monitoring Flow
```
Network Devices → Prometheus Scrapers → Prometheus TSDB
     ↓                                          ↓
Node Exporter                              Grafana Dashboards
     ↓                                          ↓
Custom Collectors ──────────────────────► Backend API ← Alert Rules
     ↓                                          ↓
PostgreSQL (alerts) ←────────────────────── Alertmanager
```

### 4.3 Security Detection Flow
```
Log Sources → Log Ingestor → Normalizer → Rule Engine → Alerts
                    ↓                    ↓
              PostgreSQL            ML Engine (Isolation Forest)
                    ↓                    ↓
              Audit Logs ──────────► Alert Enrichment → Notifications
```

### 4.4 AI Assistant Flow
```
User Query → Frontend → Backend → LLM + Tools → Tool Results → LLM → Structured Response → Frontend
                          ↓
                   Tool Executor (sandboxed)
                          ↓
                   Network Services (read-only)
```

## 5. Deployment Architecture

### 5.1 Development (Docker Compose)
```
┌─────────────────────────────────────────────┐
│            docker-compose.yml               │
├─────────────────────────────────────────────┤
│  frontend    │  backend     │  postgres    │
│  (Next.js)   │  (FastAPI)   │  (Primary)   │
├──────────────┼──────────────┼──────────────┤
│  redis       │  prometheus  │  grafana     │
│  (Cache)     │  (Metrics)   │  (Viz)       │
├──────────────┼──────────────┼──────────────┤
│  mininet     │  node-exporter               │
│  (Simulation)│  (Host Metrics)              │
└─────────────────────────────────────────────┘
```

### 5.2 Production (Kubernetes - Future)
- Namespace separation per module
- Istio for service mesh
- Cert-manager for TLS
- External Secrets Operator
- Prometheus Operator + Grafana Operator
- ArgoCD for GitOps

## 6. Security Boundaries

```
┌─────────────────────────────────────────────────────────────┐
│                    Trust Boundaries                         │
├─────────────────────────────────────────────────────────────┤
│                                                             │
│  ┌─────────────┐    ┌─────────────┐    ┌─────────────┐     │
│  │   Public    │    │  Authenticated│  │  Internal   │     │
│  │   Internet  │───►│    Users     │───►│  Services   │     │
│  └─────────────┘    └─────────────┘    └──────┬──────┘     │
│                                                │            │
│                    ┌─────────────┐             │            │
│                    │  Admin/     │─────────────┘            │
│                    │  Automation │                          │
│                    └─────────────┘                          │
│                                                             │
└─────────────────────────────────────────────────────────────┘
```

- **Public → Authenticated**: TLS 1.3, Rate limiting, WAF
- **Authenticated → Internal**: mTLS, JWT validation, RBAC enforcement
- **Internal ↔ Internal**: mTLS, Service accounts, Least privilege
- **Admin/Automation**: Separate network segment, Hardware security modules (future)

## 7. Scalability Considerations

| Component | Scaling Strategy |
|-----------|-----------------|
| Frontend | Static CDN, SSR caching |
| Backend API | Horizontal (stateless), Redis session affinity |
| Topology Service | Read replicas, Graph partitioning |
| IPAM Service | Sharding by network prefix |
| Monitoring | Prometheus federation, Thanos for long-term |
| Security Engine | Rule sharding, ML model serving (Triton/TorchServe) |
| Simulation | Ephemeral namespaces, resource quotas |
| Database | Read replicas, Connection pooling (PgBouncer) |

## 8. Technology Decisions

| Decision | Rationale |
|----------|-----------|
| FastAPI + Pydantic | Type safety, automatic OpenAPI, async performance |
| Next.js + React Flow | Best-in-class topology visualization, TypeScript |
| PostgreSQL + SQLAlchemy 2.0 | Relational integrity, async ORM, mature ecosystem |
| Redis | Sub-ms latency for caching, pub/sub for real-time |
| Prometheus + Grafana | Industry standard, PromQL, excellent visualization |
| Docker + Mininet | Local simulation without cloud costs |
| JWT RS256 | Asymmetric keys, token validation without DB lookup |
| Isolation Forest | Unsupervised, handles high-dimensional network data |

## 9. Interface Contracts

### 9.1 CloudProvider Interface
```python
class CloudProvider(ABC):
    @abstractmethod
    async def list_vpcs(self) -> List[VPC]: ...
    @abstractmethod
    async def create_vpc(self, spec: VPCSpec, dry_run: bool = True) -> VPC: ...
    @abstractmethod
    async def list_subnets(self, vpc_id: str) -> List[Subnet]: ...
    @abstractmethod
    async def list_route_tables(self, vpc_id: str) -> List[RouteTable]: ...
    @abstractmethod
    async def list_security_groups(self, vpc_id: str) -> List[SecurityGroup]: ...
    @abstractmethod
    async def list_instances(self, vpc_id: str) -> List[Instance]: ...
```

### 9.2 Topology Service Interface
```python
class TopologyService(ABC):
    @abstractmethod
    async def get_topology(self, filters: TopologyFilters) -> TopologyGraph: ...
    @abstractmethod
    async def add_node(self, node: NetworkNode) -> NetworkNode: ...
    @abstractmethod
    async def add_edge(self, edge: NetworkEdge) -> NetworkEdge: ...
    @abstractmethod
    async def compute_path(self, source: str, target: str) -> Path: ...
    @abstractmethod
    async def get_node_status(self, node_id: str) -> NodeStatus: ...
```

### 9.3 Troubleshooting Engine Interface
```python
class TroubleshootingEngine(ABC):
    @abstractmethod
    async def run_diagnostics(self, request: DiagnosticRequest) -> DiagnosticReport: ...
    @abstractmethod
    async def check_connectivity(self, source: str, target: str, port: int) -> ConnectivityResult: ...
    @abstractmethod
    async def analyze_routing(self, source: str, target: str) -> RoutingAnalysis: ...
```

## 10. Configuration Management

- **Backend**: Pydantic Settings (environment variables, `.env` files, secrets)
- **Frontend**: Next.js public/runtime config, environment variables
- **Infrastructure**: Terraform variables, Docker Compose overrides
- **Secrets**: HashiCorp Vault (production), `.env` (development)

## 11. Observability

- **Logs**: Structured JSON, correlation IDs, OpenTelemetry
- **Metrics**: RED (Rate, Errors, Duration) per service, USE (Utilization, Saturation, Errors) for resources
- **Traces**: OpenTelemetry, Jaeger (development), Tempo (production)
- **Alerts**: Multi-dimensional, routing by severity/team, runbook links

## 12. Disaster Recovery

- **RPO**: 5 minutes (PostgreSQL streaming replication)
- **RTO**: 30 minutes (automated failover)
- **Backups**: Daily logical (pg_dump), continuous physical (WAL-G)
- **Simulation**: Monthly failover drills

---
*Document Version: 1.0*
*Last Updated: 2026-11-22*