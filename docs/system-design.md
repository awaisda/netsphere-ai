# NetSphere AI — System Design Specification

## 1. Database Schema Design

### 1.1 Core Tables

#### Users & Authentication
```sql
-- Users table
CREATE TABLE users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email VARCHAR(255) UNIQUE NOT NULL,
    username VARCHAR(100) UNIQUE NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    full_name VARCHAR(200),
    is_active BOOLEAN DEFAULT TRUE,
    is_superuser BOOLEAN DEFAULT FALSE,
    mfa_enabled BOOLEAN DEFAULT FALSE,
    mfa_secret VARCHAR(32),
    last_login TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

-- Roles table
CREATE TABLE roles (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(50) UNIQUE NOT NULL,
    description TEXT,
    permissions JSONB NOT NULL DEFAULT '{}',
    created_at TIMESTAMPTZ DEFAULT NOW()
);

-- User-Role mapping
CREATE TABLE user_roles (
    user_id UUID REFERENCES users(id) ON DELETE CASCADE,
    role_id UUID REFERENCES roles(id) ON DELETE CASCADE,
    assigned_by UUID REFERENCES users(id),
    assigned_at TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (user_id, role_id)
);

-- API Keys for service-to-service auth
CREATE TABLE api_keys (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(100) NOT NULL,
    key_hash VARCHAR(255) NOT NULL,
    key_prefix VARCHAR(20) NOT NULL,
    user_id UUID REFERENCES users(id) ON DELETE CASCADE,
    scopes JSONB NOT NULL DEFAULT '[]',
    expires_at TIMESTAMPTZ,
    last_used_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

-- Sessions for JWT refresh tokens
CREATE TABLE sessions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID REFERENCES users(id) ON DELETE CASCADE,
    refresh_token_hash VARCHAR(255) NOT NULL,
    user_agent TEXT,
    ip_address INET,
    expires_at TIMESTAMPTZ NOT NULL,
    revoked_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
```

#### Network Topology
```sql
-- Network nodes (devices, cloud resources, etc.)
CREATE TABLE network_nodes (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(200) NOT NULL,
    node_type VARCHAR(50) NOT NULL, -- router, switch, server, vm, container, vpc, subnet, gateway, firewall, cloud_resource
    vendor VARCHAR(100),
    model VARCHAR(100),
    os_version VARCHAR(100),
    management_ip INET,
    location VARCHAR(200),
    rack VARCHAR(50),
    status VARCHAR(20) DEFAULT 'unknown', -- online, offline, degraded, maintenance, unknown
    metadata JSONB DEFAULT '{}',
    labels JSONB DEFAULT '[]',
    created_by UUID REFERENCES users(id),
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

-- Network connections (edges in topology graph)
CREATE TABLE network_connections (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    source_node_id UUID REFERENCES network_nodes(id) ON DELETE CASCADE,
    target_node_id UUID REFERENCES network_nodes(id) ON DELETE CASCADE,
    source_interface VARCHAR(100),
    target_interface VARCHAR(100),
    connection_type VARCHAR(50), -- ethernet, fiber, wireless, vpn, tunnel, logical
    bandwidth_mbps INTEGER,
    latency_ms DECIMAL(10,3),
    status VARCHAR(20) DEFAULT 'up', -- up, down, degraded
    metadata JSONB DEFAULT '{}',
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    CONSTRAINT no_self_loop CHECK (source_node_id != target_node_id)
);

-- Node status history for availability tracking
CREATE TABLE node_status_history (
    id BIGSERIAL PRIMARY KEY,
    node_id UUID REFERENCES network_nodes(id) ON DELETE CASCADE,
    status VARCHAR(20) NOT NULL,
    checked_at TIMESTAMPTZ DEFAULT NOW(),
    response_time_ms DECIMAL(10,3),
    error_message TEXT
);

CREATE INDEX idx_node_status_history_node_time ON node_status_history(node_id, checked_at DESC);
```

#### IP Address Management (IPAM)
```sql
-- Networks (top-level CIDR blocks)
CREATE TABLE ip_networks (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(200) NOT NULL,
    cidr CIDR NOT NULL, -- PostgreSQL inet/cidr type
    version INTEGER NOT NULL CHECK (version IN (4, 6)),
    description TEXT,
    vlan_id INTEGER,
    vrf_name VARCHAR(100),
    tenant_id UUID, -- for multi-tenancy
    created_by UUID REFERENCES users(id),
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    CONSTRAINT valid_cidr CHECK (cidr >>= '0.0.0.0/0'::cidr OR cidr >>= '::/0'::cidr)
);

-- Subnets (hierarchical, within networks)
CREATE TABLE subnets (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    network_id UUID REFERENCES ip_networks(id) ON DELETE CASCADE,
    parent_subnet_id UUID REFERENCES subnets(id) ON DELETE SET NULL,
    name VARCHAR(200) NOT NULL,
    cidr CIDR NOT NULL,
    version INTEGER NOT NULL CHECK (version IN (4, 6)),
    gateway_ip INET,
    broadcast_ip INET,
    vlan_id INTEGER,
    vrf_name VARCHAR(100),
    purpose VARCHAR(100), -- management, dmz, application, database, etc.
    description TEXT,
    is_reserved BOOLEAN DEFAULT FALSE,
    created_by UUID REFERENCES users(id),
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    CONSTRAINT subnet_within_network CHECK (cidr <<= (SELECT cidr FROM ip_networks WHERE id = network_id)),
    CONSTRAINT subnet_within_parent CHECK (parent_subnet_id IS NULL OR cidr <<= (SELECT cidr FROM subnets WHERE id = parent_subnet_id))
);

-- IP Addresses (individual allocations)
CREATE TABLE ip_addresses (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    subnet_id UUID REFERENCES subnets(id) ON DELETE CASCADE,
    ip_address INET NOT NULL,
    version INTEGER NOT NULL CHECK (version IN (4, 6)),
    status VARCHAR(20) DEFAULT 'available', -- available, allocated, reserved, conflict
    allocation_type VARCHAR(20), -- static, dhcp, slaac, reserved
    hostname VARCHAR(255),
    mac_address MACADDR,
    node_id UUID REFERENCES network_nodes(id) ON DELETE SET NULL,
    description TEXT,
    allocated_by UUID REFERENCES users(id),
    allocated_at TIMESTAMPTZ,
    expires_at TIMESTAMPTZ, -- for DHCP leases
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE (subnet_id, ip_address)
);

-- IP Reservations (for future allocations)
CREATE TABLE ip_reservations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    subnet_id UUID REFERENCES subnets(id) ON DELETE CASCADE,
    ip_address INET NOT NULL,
    mac_address MACADDR,
    hostname VARCHAR(255),
    description TEXT,
    reserved_by UUID REFERENCES users(id),
    reserved_at TIMESTAMPTZ DEFAULT NOW(),
    expires_at TIMESTAMPTZ,
    UNIQUE (subnet_id, ip_address)
);

-- Subnet utilization view (materialized for performance)
CREATE MATERIALIZED VIEW subnet_utilization AS
SELECT 
    s.id AS subnet_id,
    s.name,
    s.cidr,
    s.version,
    COUNT(CASE WHEN ip.status = 'allocated' THEN 1 END) AS allocated_count,
    COUNT(CASE WHEN ip.status = 'reserved' THEN 1 END) AS reserved_count,
    COUNT(CASE WHEN ip.status = 'available' THEN 1 END) AS available_count,
    (2 ^ (CASE WHEN s.version = 4 THEN 32 - masklen(s.cidr) ELSE 128 - masklen(s.cidr) END)) - 2 AS total_hosts,
    ROUND(
        (COUNT(CASE WHEN ip.status IN ('allocated', 'reserved') THEN 1 END)::DECIMAL / 
         NULLIF((2 ^ (CASE WHEN s.version = 4 THEN 32 - masklen(s.cidr) ELSE 128 - masklen(s.cidr) END)) - 2, 0)) * 100, 2
    ) AS utilization_pct
FROM subnets s
LEFT JOIN ip_addresses ip ON ip.subnet_id = s.id
GROUP BY s.id, s.name, s.cidr, s.version;

CREATE UNIQUE INDEX idx_subnet_utilization_id ON subnet_utilization(subnet_id);
```

#### Monitoring & Metrics
```sql
-- Metric definitions
CREATE TABLE metric_definitions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(100) UNIQUE NOT NULL,
    display_name VARCHAR(200),
    unit VARCHAR(50),
    metric_type VARCHAR(20), -- gauge, counter, histogram, summary
    description TEXT,
    retention_days INTEGER DEFAULT 30,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

-- Device metrics (stored in PostgreSQL for metadata, actual values in Prometheus)
CREATE TABLE device_metrics (
    id BIGSERIAL PRIMARY KEY,
    node_id UUID REFERENCES network_nodes(id) ON DELETE CASCADE,
    metric_definition_id UUID REFERENCES metric_definitions(id) ON DELETE CASCADE,
    value DECIMAL(20,6),
    labels JSONB DEFAULT '{}',
    recorded_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_device_metrics_node_time ON device_metrics(node_id, recorded_at DESC);
CREATE INDEX idx_device_metrics_def_time ON device_metrics(metric_definition_id, recorded_at DESC);

-- Alert rules
CREATE TABLE alert_rules (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(200) NOT NULL,
    description TEXT,
    metric_name VARCHAR(100) NOT NULL,
    condition VARCHAR(20) NOT NULL, -- gt, lt, gte, lte, eq, neq
    threshold DECIMAL(20,6) NOT NULL,
    duration_seconds INTEGER DEFAULT 60,
    severity VARCHAR(20) DEFAULT 'warning', -- info, warning, critical
    labels JSONB DEFAULT '{}',
    annotations JSONB DEFAULT '{}',
    is_enabled BOOLEAN DEFAULT TRUE,
    created_by UUID REFERENCES users(id),
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

-- Alert instances
CREATE TABLE alerts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    rule_id UUID REFERENCES alert_rules(id) ON DELETE SET NULL,
    node_id UUID REFERENCES network_nodes(id) ON DELETE SET NULL,
    metric_name VARCHAR(100),
    current_value DECIMAL(20,6),
    threshold DECIMAL(20,6),
    severity VARCHAR(20) NOT NULL,
    status VARCHAR(20) DEFAULT 'firing', -- firing, acknowledged, resolved
    labels JSONB DEFAULT '{}',
    annotations JSONB DEFAULT '{}',
    starts_at TIMESTAMPTZ DEFAULT NOW(),
    acknowledged_at TIMESTAMPTZ,
    acknowledged_by UUID REFERENCES users(id),
    resolved_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_alerts_status_time ON alerts(status, starts_at DESC);
CREATE INDEX idx_alerts_node_time ON alerts(node_id, starts_at DESC);
```

#### Security
```sql
-- Security events (normalized from various log sources)
CREATE TABLE security_events (
    id BIGSERIAL PRIMARY KEY,
    event_type VARCHAR(100) NOT NULL, -- port_scan, brute_force, unusual_traffic, unauthorized_ip, etc.
    source_ip INET,
    destination_ip INET,
    source_port INTEGER,
    destination_port INTEGER,
    protocol VARCHAR(20),
    severity VARCHAR(20) DEFAULT 'medium', -- low, medium, high, critical
    confidence DECIMAL(5,2) DEFAULT 50.0, -- 0-100
    detection_method VARCHAR(50), -- rule_based, ml_anomaly, signature
    rule_id UUID, -- reference to detection rule
    raw_log JSONB,
    enriched_data JSONB DEFAULT '{}',
    node_id UUID REFERENCES network_nodes(id) ON DELETE SET NULL,
    detected_at TIMESTAMPTZ DEFAULT NOW(),
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_security_events_type_time ON security_events(event_type, detected_at DESC);
CREATE INDEX idx_security_events_ip_time ON security_events(source_ip, detected_at DESC);
CREATE INDEX idx_security_events_severity_time ON security_events(severity, detected_at DESC);

-- Detection rules (Sigma-inspired)
CREATE TABLE detection_rules (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(200) NOT NULL,
    description TEXT,
    rule_type VARCHAR(50), -- threshold, pattern, behavioral, ml
    query TEXT NOT NULL, -- SQL/DSL for detection logic
    severity VARCHAR(20) DEFAULT 'medium',
    mitre_technique VARCHAR(50), -- MITRE ATT&CK technique ID
    is_enabled BOOLEAN DEFAULT TRUE,
    created_by UUID REFERENCES users(id),
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

-- Security alerts (correlated events)
CREATE TABLE security_alerts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    title VARCHAR(300) NOT NULL,
    description TEXT,
    severity VARCHAR(20) NOT NULL,
    status VARCHAR(20) DEFAULT 'open', -- open, investigating, acknowledged, resolved, false_positive
    source_events BIGINT[] NOT NULL, -- array of security_events IDs
    affected_nodes UUID[],
    mitre_tactics TEXT[],
    mitre_techniques TEXT[],
    assigned_to UUID REFERENCES users(id),
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    resolved_at TIMESTAMPTZ,
    resolved_by UUID REFERENCES users(id)
);

CREATE INDEX idx_security_alerts_status_time ON security_alerts(status, created_at DESC);
CREATE INDEX idx_security_alerts_severity_time ON security_alerts(severity, created_at DESC);
```

#### Troubleshooting & Diagnostics
```sql
-- Diagnostic check definitions
CREATE TABLE diagnostic_checks (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(100) UNIQUE NOT NULL,
    display_name VARCHAR(200),
    category VARCHAR(50), -- connectivity, routing, dns, firewall, performance
    description TEXT,
    check_type VARCHAR(50), -- ping, traceroute, dns_lookup, port_check, snmp, api
    parameters JSONB DEFAULT '{}',
    timeout_seconds INTEGER DEFAULT 30,
    is_enabled BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

-- Diagnostic runs
CREATE TABLE diagnostic_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(200),
    description TEXT,
    source_node_id UUID REFERENCES network_nodes(id),
    target_node_id UUID REFERENCES network_nodes(id),
    target_ip INET,
    target_port INTEGER,
    status VARCHAR(20) DEFAULT 'pending', -- pending, running, completed, failed
    initiated_by UUID REFERENCES users(id),
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

-- Diagnostic results
CREATE TABLE diagnostic_results (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id UUID REFERENCES diagnostic_runs(id) ON DELETE CASCADE,
    check_id UUID REFERENCES diagnostic_checks(id) ON DELETE CASCADE,
    status VARCHAR(20), -- pass, fail, warning, skipped
    output TEXT,
    evidence JSONB DEFAULT '{}',
    duration_ms INTEGER,
    executed_at TIMESTAMPTZ DEFAULT NOW()
);

-- Diagnostic reports (aggregated findings)
CREATE TABLE diagnostic_reports (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id UUID REFERENCES diagnostic_runs(id) ON DELETE CASCADE,
    problem_summary TEXT NOT NULL,
    root_cause TEXT,
    evidence JSONB DEFAULT '{}',
    affected_nodes UUID[],
    severity VARCHAR(20),
    recommended_solution TEXT,
    confidence_score DECIMAL(5,2), -- 0-100
    generated_by VARCHAR(50), -- auto, ai_assistant, manual
    created_at TIMESTAMPTZ DEFAULT NOW()
);
```

#### AI Assistant
```sql
-- AI Conversations
CREATE TABLE ai_conversations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID REFERENCES users(id) ON DELETE CASCADE,
    title VARCHAR(300),
    model VARCHAR(100),
    system_prompt TEXT,
    context_window_size INTEGER DEFAULT 8192,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

-- AI Messages
CREATE TABLE ai_messages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id UUID REFERENCES ai_conversations(id) ON DELETE CASCADE,
    role VARCHAR(20) NOT NULL, -- user, assistant, tool
    content TEXT,
    tool_calls JSONB DEFAULT '[]',
    tool_results JSONB DEFAULT '[]',
    tokens_used INTEGER,
    model VARCHAR(100),
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_ai_messages_conv_time ON ai_messages(conversation_id, created_at);

-- AI Tool Definitions (for tool calling)
CREATE TABLE ai_tools (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(100) UNIQUE NOT NULL,
    description TEXT NOT NULL,
    parameters_schema JSONB NOT NULL, -- JSON Schema
    return_schema JSONB,
    is_destructive BOOLEAN DEFAULT FALSE,
    requires_approval BOOLEAN DEFAULT FALSE,
    category VARCHAR(50), -- topology, ipam, monitoring, security, diagnostics, cloud
    is_enabled BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
```

#### Automation
```sql
-- Automation job definitions
CREATE TABLE automation_jobs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(200) NOT NULL,
    description TEXT,
    job_type VARCHAR(50), -- diagnostic, validation, alert_generation, connectivity_test, report_generation
    schedule_cron VARCHAR(100), -- cron expression for scheduled jobs
    parameters JSONB DEFAULT '{}',
    target_nodes UUID[],
    is_enabled BOOLEAN DEFAULT TRUE,
    requires_approval BOOLEAN DEFAULT FALSE,
    dry_run_by_default BOOLEAN DEFAULT TRUE,
    created_by UUID REFERENCES users(id),
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

-- Automation job runs
CREATE TABLE automation_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    job_id UUID REFERENCES automation_jobs(id) ON DELETE CASCADE,
    status VARCHAR(20) DEFAULT 'pending', -- pending, waiting_approval, running, completed, failed, cancelled
    trigger_type VARCHAR(20), -- manual, scheduled, event_driven
    parameters JSONB DEFAULT '{}',
    dry_run BOOLEAN DEFAULT TRUE,
    approval_requested_at TIMESTAMPTZ,
    approved_at TIMESTAMPTZ,
    approved_by UUID REFERENCES users(id),
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    result_summary TEXT,
    error_message TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

-- Approval workflow
CREATE TABLE approval_requests (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id UUID REFERENCES automation_runs(id) ON DELETE CASCADE,
    requested_by UUID REFERENCES users(id),
    approvers UUID[] NOT NULL,
    approval_type VARCHAR(20), -- any, all, majority
    status VARCHAR(20) DEFAULT 'pending', -- pending, approved, rejected, expired
    expires_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    resolved_at TIMESTAMPTZ
);
```

#### Audit & Cloud Integration
```sql
-- Audit logs (immutable)
CREATE TABLE audit_logs (
    id BIGSERIAL PRIMARY KEY,
    user_id UUID REFERENCES users(id) ON DELETE SET NULL,
    action VARCHAR(100) NOT NULL,
    resource_type VARCHAR(50),
    resource_id UUID,
    old_values JSONB,
    new_values JSONB,
    ip_address INET,
    user_agent TEXT,
    request_id UUID,
    status VARCHAR(20), -- success, failure, partial
    error_message TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_audit_logs_user_time ON audit_logs(user_id, created_at DESC);
CREATE INDEX idx_audit_logs_resource_time ON audit_logs(resource_type, resource_id, created_at DESC);
CREATE INDEX idx_audit_logs_action_time ON audit_logs(action, created_at DESC);

-- Cloud provider configurations
CREATE TABLE cloud_providers (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(100) NOT NULL,
    provider_type VARCHAR(50) NOT NULL, -- aws, azure, gcp, simulated
    region VARCHAR(100),
    credentials_ref VARCHAR(200), -- reference to secret store
    is_simulated BOOLEAN DEFAULT FALSE,
    is_active BOOLEAN DEFAULT TRUE,
    config JSONB DEFAULT '{}',
    created_by UUID REFERENCES users(id),
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

-- Cloud resources (synced from providers)
CREATE TABLE cloud_resources (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    provider_id UUID REFERENCES cloud_providers(id) ON DELETE CASCADE,
    resource_type VARCHAR(100) NOT NULL, -- vpc, subnet, instance, security_group, etc.
    resource_id VARCHAR(200) NOT NULL, -- provider-specific ID
    name VARCHAR(200),
    region VARCHAR(100),
    properties JSONB DEFAULT '{}',
    tags JSONB DEFAULT '{}',
    node_id UUID REFERENCES network_nodes(id) ON DELETE SET NULL,
    last_synced_at TIMESTAMPTZ DEFAULT NOW(),
    created_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE (provider_id, resource_type, resource_id)
);
```

### 1.2 Key Indexes Summary
- All foreign keys indexed
- Time-series tables: composite indexes on (entity_id, timestamp DESC)
- Search tables: GIN indexes on JSONB columns
- IPAM: GiST indexes on CIDR columns for network containment queries

---

## 2. API Specification (OpenAPI 3.1)

### 2.1 Authentication Endpoints
```yaml
openapi: 3.1.0
info:
  title: NetSphere AI API
  version: 1.0.0
  description: Intelligent Cloud Networking & Security Platform API
  contact:
    name: NetSphere AI Team
servers:
  - url: http://localhost:8000/api/v1
    description: Development server

components:
  securitySchemes:
    BearerAuth:
      type: http
      scheme: bearer
      bearerFormat: JWT
    ApiKeyAuth:
      type: apiKey
      in: header
      name: X-API-Key

  schemas:
    Token:
      type: object
      properties:
        access_token:
          type: string
        refresh_token:
          type: string
        token_type:
          type: string
          enum: [bearer]
        expires_in:
          type: integer

    UserCreate:
      type: object
      required: [email, username, password]
      properties:
        email:
          type: string
          format: email
        username:
          type: string
          minLength: 3
          maxLength: 50
        password:
          type: string
          minLength: 12
          maxLength: 128
        full_name:
          type: string
          maxLength: 200

    UserResponse:
      type: object
      properties:
        id:
          type: string
          format: uuid
        email:
          type: string
          format: email
        username:
          type: string
        full_name:
          type: string
        is_active:
          type: boolean
        is_superuser:
          type: boolean
        created_at:
          type: string
          format: date-time

paths:
  /auth/register:
    post:
      summary: Register new user
      tags: [Authentication]
      requestBody:
        required: true
        content:
          application/json:
            schema:
              $ref: '#/components/schemas/UserCreate'
      responses:
        '201':
          description: User created
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/UserResponse'
        '400':
          $ref: '#/components/responses/ValidationError'
        '409':
          $ref: '#/components/responses/ConflictError'

  /auth/login:
    post:
      summary: Login and obtain tokens
      tags: [Authentication]
      requestBody:
        required: true
        content:
          application/x-www-form-urlencoded:
            schema:
              type: object
              required: [username, password]
              properties:
                username:
                  type: string
                password:
                  type: string
      responses:
        '200':
          description: Tokens issued
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/Token'
        '401':
          $ref: '#/components/responses/UnauthorizedError'

  /auth/refresh:
    post:
      summary: Refresh access token
      tags: [Authentication]
      security:
        - BearerAuth: []
      responses:
        '200':
          description: New access token
          content:
            application/json:
              schema:
                type: object
                properties:
                  access_token:
                    type: string
                  token_type:
                    type: string
                    enum: [bearer]
                  expires_in:
                    type: integer

  /auth/me:
    get:
      summary: Get current user profile
      tags: [Authentication]
      security:
        - BearerAuth: []
      responses:
        '200':
          description: Current user
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/UserResponse'

  /auth/mfa/enable:
    post:
      summary: Enable MFA
      tags: [Authentication]
      security:
        - BearerAuth: []
      responses:
        '200':
          description: MFA secret and QR code
          content:
            application/json:
              schema:
                type: object
                properties:
                  secret:
                    type: string
                  qr_code:
                    type: string
                  backup_codes:
                    type: array
                    items:
                      type: string

  /auth/mfa/verify:
    post:
      summary: Verify MFA code
      tags: [Authentication]
      security:
        - BearerAuth: []
      requestBody:
        required: true
        content:
          application/json:
            schema:
              type: object
              required: [code]
              properties:
                code:
                  type: string
                  pattern: '^\d{6}$'
      responses:
        '200':
          description: MFA enabled
```

### 2.2 Network Topology Endpoints
```yaml
paths:
  /topology:
    get:
      summary: Get network topology graph
      tags: [Topology]
      security:
        - BearerAuth: []
      parameters:
        - name: node_types
          in: query
          schema:
            type: array
            items:
              type: string
              enum: [router, switch, server, vm, container, vpc, subnet, gateway, firewall, cloud_resource]
        - name: status
          in: query
          schema:
            type: array
            items:
              type: string
              enum: [online, offline, degraded, maintenance, unknown]
        - name: include_connections
          in: query
          schema:
            type: boolean
            default: true
        - name: depth
          in: query
          schema:
            type: integer
            minimum: 1
            maximum: 10
            default: 3
      responses:
        '200':
          description: Topology graph
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/TopologyGraph'

    post:
      summary: Create network node
      tags: [Topology]
      security:
        - BearerAuth: []
      requestBody:
        required: true
        content:
          application/json:
            schema:
              $ref: '#/components/schemas/NodeCreate'
      responses:
        '201':
          description: Node created
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/NodeResponse'

  /topology/nodes/{node_id}:
    get:
      summary: Get node details
      tags: [Topology]
      security:
        - BearerAuth: []
      parameters:
        - name: node_id
          in: path
          required: true
          schema:
            type: string
            format: uuid
      responses:
        '200':
          description: Node details
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/NodeDetailResponse'

    patch:
      summary: Update node
      tags: [Topology]
      security:
        - BearerAuth: []
      parameters:
        - name: node_id
          in: path
          required: true
          schema:
            type: string
            format: uuid
      requestBody:
        required: true
        content:
          application/json:
            schema:
              $ref: '#/components/schemas/NodeUpdate'
      responses:
        '200':
          description: Updated node
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/NodeResponse'

    delete:
      summary: Delete node
      tags: [Topology]
      security:
        - BearerAuth: []
      parameters:
        - name: node_id
          in: path
          required: true
          schema:
            type: string
            format: uuid
      responses:
        '204':
          description: Node deleted

  /topology/connections:
    post:
      summary: Create connection between nodes
      tags: [Topology]
      security:
        - BearerAuth: []
      requestBody:
        required: true
        content:
          application/json:
            schema:
              $ref: '#/components/schemas/ConnectionCreate'
      responses:
        '201':
          description: Connection created
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/ConnectionResponse'

  /topology/connections/{connection_id}:
    delete:
      summary: Delete connection
      tags: [Topology]
      security:
        - BearerAuth: []
      parameters:
        - name: connection_id
          in: path
          required: true
          schema:
            type: string
            format: uuid
      responses:
        '204':
          description: Connection deleted

  /topology/path:
    get:
      summary: Compute path between nodes
      tags: [Topology]
      security:
        - BearerAuth: []
      parameters:
        - name: source
          in: query
          required: true
          schema:
            type: string
            format: uuid
        - name: target
          in: query
          required: true
          schema:
            type: string
            format: uuid
        - name: algorithm
          in: query
          schema:
            type: string
            enum: [dijkstra, bfs, astar]
            default: dijkstra
      responses:
        '200':
          description: Computed path
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/PathResponse'

  /topology/nodes/{node_id}/status:
    get:
      summary: Get node status
      tags: [Topology]
      security:
        - BearerAuth: []
      parameters:
        - name: node_id
          in: path
          required: true
          schema:
            type: string
            format: uuid
      responses:
        '200':
          description: Node status
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/NodeStatusResponse'
```

### 2.3 IPAM Endpoints
```yaml
paths:
  /ipam/networks:
    get:
      summary: List IP networks
      tags: [IPAM]
      security:
        - BearerAuth: []
      parameters:
        - name: version
          in: query
          schema:
            type: integer
            enum: [4, 6]
        - name: page
          in: query
          schema:
            type: integer
            default: 1
        - name: page_size
          in: query
          schema:
            type: integer
            default: 20
            maximum: 100
      responses:
        '200':
          description: Paginated networks
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/PaginatedNetworks'

    post:
      summary: Create IP network
      tags: [IPAM]
      security:
        - BearerAuth: []
      requestBody:
        required: true
        content:
          application/json:
            schema:
              $ref: '#/components/schemas/NetworkCreate'
      responses:
        '201':
          description: Network created
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/NetworkResponse'

  /ipam/networks/{network_id}:
    get:
      summary: Get network with subnets
      tags: [IPAM]
      security:
        - BearerAuth: []
      parameters:
        - name: network_id
          in: path
          required: true
          schema:
            type: string
            format: uuid
      responses:
        '200':
          description: Network details
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/NetworkDetailResponse'

  /ipam/subnets:
    get:
      summary: List subnets
      tags: [IPAM]
      security:
        - BearerAuth: []
      parameters:
        - name: network_id
          in: query
          schema:
            type: string
            format: uuid
        - name: parent_subnet_id
          in: query
          schema:
            type: string
            format: uuid
      responses:
        '200':
          description: Subnet list
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/SubnetListResponse'

    post:
      summary: Create subnet
      tags: [IPAM]
      security:
        - BearerAuth: []
      requestBody:
        required: true
        content:
          application/json:
            schema:
              $ref: '#/components/schemas/SubnetCreate'
      responses:
        '201':
          description: Subnet created
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/SubnetResponse'

  /ipam/subnets/{subnet_id}/utilization:
    get:
      summary: Get subnet utilization
      tags: [IPAM]
      security:
        - BearerAuth: []
      parameters:
        - name: subnet_id
          in: path
          required: true
          schema:
            type: string
            format: uuid
      responses:
        '200':
          description: Utilization details
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/SubnetUtilizationResponse'

  /ipam/subnets/{subnet_id}/addresses:
    get:
      summary: List IP addresses in subnet
      tags: [IPAM]
      security:
        - BearerAuth: []
      parameters:
        - name: subnet_id
          in: path
          required: true
          schema:
            type: string
            format: uuid
        - name: status
          in: query
          schema:
            type: array
            items:
              type: string
              enum: [available, allocated, reserved, conflict]
      responses:
        '200':
          description: IP addresses
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/IPAddressListResponse'

    post:
      summary: Allocate IP address
      tags: [IPAM]
      security:
        - BearerAuth: []
      parameters:
        - name: subnet_id
          in: path
          required: true
          schema:
            type: string
            format: uuid
      requestBody:
        required: true
        content:
          application/json:
            schema:
              $ref: '#/components/schemas/IPAllocateRequest'
      responses:
        '201':
          description: IP allocated
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/IPAddressResponse'

  /ipam/addresses/{address_id}:
    patch:
      summary: Update IP address
      tags: [IPAM]
      security:
        - BearerAuth: []
      parameters:
        - name: address_id
          in: path
          required: true
          schema:
            type: string
            format: uuid
      requestBody:
        required: true
        content:
          application/json:
            schema:
              $ref: '#/components/schemas/IPAddressUpdate'
      responses:
        '200':
          description: Updated IP address
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/IPAddressResponse'

    delete:
      summary: Release IP address
      tags: [IPAM]
      security:
        - BearerAuth: []
      parameters:
        - name: address_id
          in: path
          required: true
          schema:
            type: string
            format: uuid
      responses:
        '204':
          description: IP released

  /ipam/calculate:
    post:
      summary: CIDR calculations
      tags: [IPAM]
      security:
        - BearerAuth: []
      requestBody:
        required: true
        content:
          application/json:
            schema:
              $ref: '#/components/schemas/CIDRCalculationRequest'
      responses:
        '200':
          description: Calculation results
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/CIDRCalculationResponse'
```

### 2.4 Monitoring Endpoints
```yaml
paths:
  /monitoring/metrics:
    get:
      summary: Query metrics
      tags: [Monitoring]
      security:
        - BearerAuth: []
      parameters:
        - name: node_id
          in: query
          schema:
            type: string
            format: uuid
        - name: metric_names
          in: query
          schema:
            type: array
            items:
              type: string
        - name: start
          in: query
          required: true
          schema:
            type: string
            format: date-time
        - name: end
          in: query
          required: true
          schema:
            type: string
            format: date-time
        - name: step
          in: query
          schema:
            type: string
            default: "1m"
      responses:
        '200':
          description: Metric data
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/MetricQueryResponse'

  /monitoring/nodes/{node_id}/health:
    get:
      summary: Get node health score
      tags: [Monitoring]
      security:
        - BearerAuth: []
      parameters:
        - name: node_id
          in: path
          required: true
          schema:
            type: string
            format: uuid
      responses:
        '200':
          description: Health score
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/NodeHealthResponse'

  /monitoring/alerts:
    get:
      summary: List alerts
      tags: [Monitoring]
      security:
        - BearerAuth: []
      parameters:
        - name: status
          in: query
          schema:
            type: array
            items:
              type: string
              enum: [firing, acknowledged, resolved]
        - name: severity
          in: query
          schema:
            type: array
            items:
              type: string
              enum: [info, warning, critical]
        - name: node_id
          in: query
          schema:
            type: string
            format: uuid
      responses:
        '200':
          description: Alert list
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/AlertListResponse'

  /monitoring/alerts/{alert_id}/acknowledge:
    post:
      summary: Acknowledge alert
      tags: [Monitoring]
      security:
        - BearerAuth: []
      parameters:
        - name: alert_id
          in: path
          required: true
          schema:
            type: string
            format: uuid
      responses:
        '200':
          description: Alert acknowledged

  /monitoring/rules:
    get:
      summary: List alert rules
      tags: [Monitoring]
      security:
        - BearerAuth: []
      responses:
        '200':
          description: Alert rules
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/AlertRuleListResponse'

    post:
      summary: Create alert rule
      tags: [Monitoring]
      security:
        - BearerAuth: []
      requestBody:
        required: true
        content:
          application/json:
            schema:
              $ref: '#/components/schemas/AlertRuleCreate'
      responses:
        '201':
          description: Rule created
```

### 2.5 Security Endpoints
```yaml
paths:
  /security/events:
    get:
      summary: List security events
      tags: [Security]
      security:
        - BearerAuth: []
      parameters:
        - name: event_type
          in: query
          schema:
            type: string
        - name: severity
          in: query
          schema:
            type: array
            items:
              type: string
              enum: [low, medium, high, critical]
        - name: source_ip
          in: query
          schema:
            type: string
            format: ipv4
        - name: start
          in: query
          schema:
            type: string
            format: date-time
        - name: end
          in: query
          schema:
            type: string
            format: date-time
      responses:
        '200':
          description: Security events
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/SecurityEventListResponse'

  /security/alerts:
    get:
      summary: List security alerts
      tags: [Security]
      security:
        - BearerAuth: []
      responses:
        '200':
          description: Security alerts
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/SecurityAlertListResponse'

  /security/alerts/{alert_id}:
    patch:
      summary: Update security alert status
      tags: [Security]
      security:
        - BearerAuth: []
      parameters:
        - name: alert_id
          in: path
          required: true
          schema:
            type: string
            format: uuid
      requestBody:
        required: true
        content:
          application/json:
            schema:
              type: object
              properties:
                status:
                  type: string
                  enum: [open, investigating, acknowledged, resolved, false_positive]
                assigned_to:
                  type: string
                  format: uuid
      responses:
        '200':
          description: Updated alert

  /security/rules:
    get:
      summary: List detection rules
      tags: [Security]
      security:
        - BearerAuth: []
      responses:
        '200':
          description: Detection rules

    post:
      summary: Create detection rule
      tags: [Security]
      security:
        - BearerAuth: []
      requestBody:
        required: true
        content:
          application/json:
            schema:
              $ref: '#/components/schemas/DetectionRuleCreate'
      responses:
        '201':
          description: Rule created
```

### 2.6 Diagnostics Endpoints
```yaml
paths:
  /diagnostics/checks:
    get:
      summary: List available diagnostic checks
      tags: [Diagnostics]
      security:
        - BearerAuth: []
      responses:
        '200':
          description: Diagnostic checks
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/DiagnosticCheckListResponse'

  /diagnostics/runs:
    get:
      summary: List diagnostic runs
      tags: [Diagnostics]
      security:
        - BearerAuth: []
      responses:
        '200':
          description: Diagnostic runs

    post:
      summary: Start diagnostic run
      tags: [Diagnostics]
      security:
        - BearerAuth: []
      requestBody:
        required: true
        content:
          application/json:
            schema:
              $ref: '#/components/schemas/DiagnosticRunCreate'
      responses:
        '201':
          description: Diagnostic run started
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/DiagnosticRunResponse'

  /diagnostics/runs/{run_id}:
    get:
      summary: Get diagnostic run with results
      tags: [Diagnostics]
      security:
        - BearerAuth: []
      parameters:
        - name: run_id
          in: path
          required: true
          schema:
            type: string
            format: uuid
      responses:
        '200':
          description: Diagnostic run details
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/DiagnosticRunDetailResponse'

  /diagnostics/runs/{run_id}/report:
    get:
      summary: Get diagnostic report
      tags: [Diagnostics]
      security:
        - BearerAuth: []
      parameters:
        - name: run_id
          in: path
          required: true
          schema:
            type: string
            format: uuid
      responses:
        '200':
          description: Diagnostic report
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/DiagnosticReportResponse'

  /diagnostics/connectivity:
    post:
      summary: Test connectivity between nodes
      tags: [Diagnostics]
      security:
        - BearerAuth: []
      requestBody:
        required: true
        content:
          application/json:
            schema:
              $ref: '#/components/schemas/ConnectivityTestRequest'
      responses:
        '200':
          description: Connectivity test result
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/ConnectivityTestResponse'
```

### 2.7 AI Assistant Endpoints
```yaml
paths:
  /ai/conversations:
    get:
      summary: List conversations
      tags: [AI Assistant]
      security:
        - BearerAuth: []
      responses:
        '200':
          description: Conversation list
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/ConversationListResponse'

    post:
      summary: Create conversation
      tags: [AI Assistant]
      security:
        - BearerAuth: []
      requestBody:
        required: true
        content:
          application/json:
            schema:
              $ref: '#/components/schemas/ConversationCreate'
      responses:
        '201':
          description: Conversation created

  /ai/conversations/{conversation_id}:
    get:
      summary: Get conversation with messages
      tags: [AI Assistant]
      security:
        - BearerAuth: []
      parameters:
        - name: conversation_id
          in: path
          required: true
          schema:
            type: string
            format: uuid
      responses:
        '200':
          description: Conversation
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/ConversationDetailResponse'

  /ai/conversations/{conversation_id}/messages:
    post:
      summary: Send message to AI
      tags: [AI Assistant]
      security:
        - BearerAuth: []
      parameters:
        - name: conversation_id
          in: path
          required: true
          schema:
            type: string
            format: uuid
      requestBody:
        required: true
        content:
          application/json:
            schema:
              $ref: '#/components/schemas/MessageCreate'
      responses:
        '200':
          description: AI response
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/MessageResponse'

  /ai/tools:
    get:
      summary: List available AI tools
      tags: [AI Assistant]
      security:
        - BearerAuth: []
      responses:
        '200':
          description: AI tools
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/AIToolListResponse'
```

### 2.8 Automation Endpoints
```yaml
paths:
  /automation/jobs:
    get:
      summary: List automation jobs
      tags: [Automation]
      security:
        - BearerAuth: []
      responses:
        '200':
          description: Automation jobs

    post:
      summary: Create automation job
      tags: [Automation]
      security:
        - BearerAuth: []
      requestBody:
        required: true
        content:
          application/json:
            schema:
              $ref: '#/components/schemas/AutomationJobCreate'
      responses:
        '201':
          description: Job created

  /automation/jobs/{job_id}/run:
    post:
      summary: Trigger job run
      tags: [Automation]
      security:
        - BearerAuth: []
      parameters:
        - name: job_id
          in: path
          required: true
          schema:
            type: string
            format: uuid
      requestBody:
        content:
          application/json:
            schema:
              type: object
              properties:
                parameters:
                  type: object
                dry_run:
                  type: boolean
                  default: true
      responses:
        '201':
          description: Job run started
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/AutomationRunResponse'

  /automation/runs:
    get:
      summary: List automation runs
      tags: [Automation]
      security:
        - BearerAuth: []
      responses:
        '200':
          description: Automation runs

  /automation/runs/{run_id}:
    get:
      summary: Get automation run details
      tags: [Automation]
      security:
        - BearerAuth: []
      parameters:
        - name: run_id
          in: path
          required: true
          schema:
            type: string
            format: uuid
      responses:
        '200':
          description: Automation run details

  /automation/runs/{run_id}/approve:
    post:
      summary: Approve automation run
      tags: [Automation]
      security:
        - BearerAuth: []
      parameters:
        - name: run_id
          in: path
          required: true
          schema:
            type: string
            format: uuid
      responses:
        '200':
          description: Run approved

  /automation/runs/{run_id}/reject:
    post:
      summary: Reject automation run
      tags: [Automation]
      security:
        - BearerAuth: []
      parameters:
        - name: run_id
          in: path
          required: true
          schema:
            type: string
            format: uuid
      requestBody:
        required: true
        content:
          application/json:
            schema:
              type: object
              properties:
                reason:
                  type: string
      responses:
        '200':
          description: Run rejected
```

### 2.9 Simulation Lab Endpoints
```yaml
paths:
  /simulation/topologies:
    get:
      summary: List simulation topologies
      tags: [Simulation]
      security:
        - BearerAuth: []
      responses:
        '200':
          description: Simulation topologies

    post:
      summary: Create simulation topology
      tags: [Simulation]
      security:
        - BearerAuth: []
      requestBody:
        required: true
        content:
          application/json:
            schema:
              $ref: '#/components/schemas/SimulationTopologyCreate'
      responses:
        '201':
          description: Topology created

  /simulation/topologies/{topology_id}:
    get:
      summary: Get simulation topology
      tags: [Simulation]
      security:
        - BearerAuth: []
      parameters:
        - name: topology_id
          in: path
          required: true
          schema:
            type: string
            format: uuid
      responses:
        '200':
          description: Simulation topology

    post:
      summary: Deploy simulation
      tags: [Simulation]
      security:
        - BearerAuth: []
      parameters:
        - name: topology_id
          in: path
          required: true
          schema:
            type: string
            format: uuid
      responses:
        '200':
          description: Simulation deployed

    delete:
      summary: Destroy simulation
      tags: [Simulation]
      security:
        - BearerAuth: []
      parameters:
        - name: topology_id
          in: path
          required: true
          schema:
            type: string
            format: uuid
      responses:
        '200':
          description: Simulation destroyed

  /simulation/topologies/{topology_id}/impairments:
    post:
      summary: Inject network impairment
      tags: [Simulation]
      security:
        - BearerAuth: []
      parameters:
        - name: topology_id
          in: path
          required: true
          schema:
            type: string
            format: uuid
      requestBody:
        required: true
        content:
          application/json:
            schema:
              $ref: '#/components/schemas/ImpairmentCreate'
      responses:
        '200':
          description: Impairment injected
```

### 2.10 Cloud Integration Endpoints
```yaml
paths:
  /cloud/providers:
    get:
      summary: List cloud providers
      tags: [Cloud]
      security:
        - BearerAuth: []
      responses:
        '200':
          description: Cloud providers

    post:
      summary: Add cloud provider
      tags: [Cloud]
      security:
        - BearerAuth: []
      requestBody:
        required: true
        content:
          application/json:
            schema:
              $ref: '#/components/schemas/CloudProviderCreate'
      responses:
        '201':
          description: Provider added

  /cloud/providers/{provider_id}/sync:
    post:
      summary: Sync resources from provider
      tags: [Cloud]
      security:
        - BearerAuth: []
      parameters:
        - name: provider_id
          in: path
          required: true
          schema:
            type: string
            format: uuid
      responses:
        '200':
          description: Sync completed

  /cloud/providers/{provider_id}/resources:
    get:
      summary: List cloud resources
      tags: [Cloud]
      security:
        - BearerAuth: []
      parameters:
        - name: provider_id
          in: path
          required: true
          schema:
            type: string
            format: uuid
        - name: resource_type
          in: query
          schema:
            type: string
      responses:
        '200':
          description: Cloud resources
```

### 2.11 Common Response Schemas
```yaml
components:
  responses:
    ValidationError:
      description: Validation error
      content:
        application/json:
          schema:
            type: object
            properties:
              detail:
                type: array
                items:
                  type: object
                  properties:
                    loc:
                      type: array
                      items:
                        type: string
                    msg:
                      type: string
                    type:
                      type: string

    UnauthorizedError:
      description: Unauthorized
      content:
        application/json:
          schema:
            type: object
            properties:
              detail:
                type: string

    ConflictError:
      description: Resource conflict
      content:
        application/json:
          schema:
            type: object
            properties:
              detail:
                type: string

    NotFoundError:
      description: Not found
      content:
        application/json:
          schema:
            type: object
            properties:
              detail:
                type: string

  schemas:
    PaginatedResponse:
      type: object
      properties:
        items:
          type: array
          items:
            type: object
        total:
          type: integer
        page:
          type: integer
        page_size:
          type: integer
        pages:
          type: integer

    TopologyGraph:
      type: object
      properties:
        nodes:
          type: array
          items:
            $ref: '#/components/schemas/NodeResponse'
        edges:
          type: array
          items:
            $ref: '#/components/schemas/ConnectionResponse'

    NodeCreate:
      type: object
      required: [name, node_type]
      properties:
        name:
          type: string
          maxLength: 200
        node_type:
          type: string
          enum: [router, switch, server, vm, container, vpc, subnet, gateway, firewall, cloud_resource]
        vendor:
          type: string
        model:
          type: string
        os_version:
          type: string
        management_ip:
          type: string
          format: ipv4
        location:
          type: string
        rack:
          type: string
        metadata:
          type: object
        labels:
          type: array
          items:
            type: string

    NodeResponse:
      type: object
      properties:
        id:
          type: string
          format: uuid
        name:
          type: string
        node_type:
          type: string
        vendor:
          type: string
        model:
          type: string
        management_ip:
          type: string
        status:
          type: string
        created_at:
          type: string
          format: date-time

    NodeDetailResponse:
      allOf:
        - $ref: '#/components/schemas/NodeResponse'
        - type: object
          properties:
            os_version:
              type: string
            location:
              type: string
            rack:
              type: string
            metadata:
              type: object
            labels:
              type: array
              items:
                type: string
            connections:
              type: array
              items:
                $ref: '#/components/schemas/ConnectionResponse'

    NodeUpdate:
      type: object
      properties:
        name:
          type: string
        vendor:
          type: string
        model:
          type: string
        os_version:
          type: string
        management_ip:
          type: string
          format: ipv4
        location:
          type: string
        rack:
          type: string
        metadata:
          type: object
        labels:
          type: array
          items:
            type: string

    ConnectionCreate:
      type: object
      required: [source_node_id, target_node_id]
      properties:
        source_node_id:
          type: string
          format: uuid
        target_node_id:
          type: string
          format: uuid
        source_interface:
          type: string
        target_interface:
          type: string
        connection_type:
          type: string
          enum: [ethernet, fiber, wireless, vpn, tunnel, logical]
        bandwidth_mbps:
          type: integer
        latency_ms:
          type: number
        metadata:
          type: object

    ConnectionResponse:
      type: object
      properties:
        id:
          type: string
          format: uuid
        source_node_id:
          type: string
          format: uuid
        target_node_id:
          type: string
          format: uuid
        source_interface:
          type: string
        target_interface:
          type: string
        connection_type:
          type: string
        bandwidth_mbps:
          type: integer
        latency_ms:
          type: number
        status:
          type: string

    PathResponse:
      type: object
      properties:
        path:
          type: array
          items:
            type: string
            format: uuid
        total_latency_ms:
          type: number
        total_bandwidth_mbps:
          type: integer
        hops:
          type: integer

    NodeStatusResponse:
      type: object
      properties:
        node_id:
          type: string
          format: uuid
        status:
          type: string
        last_check:
          type: string
          format: date-time
        response_time_ms:
          type: number
        uptime_percentage:
          type: number

    NetworkCreate:
      type: object
      required: [name, cidr]
      properties:
        name:
          type: string
        cidr:
          type: string
        description:
          type: string
        vlan_id:
          type: integer
        vrf_name:
          type: string

    NetworkResponse:
      type: object
      properties:
        id:
          type: string
          format: uuid
        name:
          type: string
        cidr:
          type: string
        version:
          type: integer
        description:
          type: string
        created_at:
          type: string
          format: date-time

    NetworkDetailResponse:
      allOf:
        - $ref: '#/components/schemas/NetworkResponse'
        - type: object
          properties:
            subnets:
              type: array
              items:
                $ref: '#/components/schemas/SubnetResponse'

    SubnetCreate:
      type: object
      required: [network_id, name, cidr]
      properties:
        network_id:
          type: string
          format: uuid
        parent_subnet_id:
          type: string
          format: uuid
        name:
          type: string
        cidr:
          type: string
        gateway_ip:
          type: string
          format: ipv4
        vlan_id:
          type: integer
        vrf_name:
          type: string
        purpose:
          type: string
        description:
          type: string

    SubnetResponse:
      type: object
      properties:
        id:
          type: string
          format: uuid
        network_id:
          type: string
          format: uuid
        parent_subnet_id:
          type: string
          format: uuid
        name:
          type: string
        cidr:
          type: string
        version:
          type: integer
        gateway_ip:
          type: string
        purpose:
          type: string
        created_at:
          type: string
          format: date-time

    SubnetListResponse:
      type: object
      properties:
        subnets:
          type: array
          items:
            $ref: '#/components/schemas/SubnetResponse'

    SubnetUtilizationResponse:
      type: object
      properties:
        subnet_id:
          type: string
          format: uuid
        name:
          type: string
        cidr:
          type: string
        total_hosts:
          type: integer
        allocated_count:
          type: integer
        reserved_count:
          type: integer
        available_count:
          type: integer
        utilization_pct:
          type: number

    IPAllocateRequest:
      type: object
      properties:
        ip_address:
          type: string
          format: ipv4
        allocation_type:
          type: string
          enum: [static, dhcp, reserved]
        hostname:
          type: string
        mac_address:
          type: string
        node_id:
          type: string
          format: uuid
        description:
          type: string

    IPAddressResponse:
      type: object
      properties:
        id:
          type: string
          format: uuid
        subnet_id:
          type: string
          format: uuid
        ip_address:
          type: string
        status:
          type: string
        allocation_type:
          type: string
        hostname:
          type: string
        node_id:
          type: string
          format: uuid

    IPAddressListResponse:
      type: object
      properties:
        addresses:
          type: array
          items:
            $ref: '#/components/schemas/IPAddressResponse'

    IPAddressUpdate:
      type: object
      properties:
        status:
          type: string
          enum: [available, allocated, reserved, conflict]
        hostname:
          type: string
        description:
          type: string

    CIDRCalculationRequest:
      type: object
      required: [cidr]
      properties:
        cidr:
          type: string
        subnet_count:
          type: integer
        hosts_per_subnet:
          type: integer

    CIDRCalculationResponse:
      type: object
      properties:
        network_address:
          type: string
        broadcast_address:
          type: string
        first_host:
          type: string
        last_host:
          type: string
        total_hosts:
          type: integer
        usable_hosts:
          type: integer
        subnet_mask:
          type: string
        wildcard_mask:
          type: string
        subnets:
          type: array
          items:
            type: object
            properties:
              cidr:
                type: string
              network_address:
                type: string
              broadcast_address:
                type: string
              usable_hosts:
                type: integer

    MetricQueryResponse:
      type: object
      properties:
        results:
          type: array
          items:
            type: object
            properties:
              metric_name:
                type: string
              labels:
                type: object
              values:
                type: array
                items:
                  type: array
                  items:
                    type: number

    NodeHealthResponse:
      type: object
      properties:
        node_id:
          type: string
          format: uuid
        health_score:
          type: number
        status:
          type: string
        metrics:
          type: object
        issues:
          type: array
          items:
            type: object

    AlertListResponse:
      type: object
      properties:
        alerts:
          type: array
          items:
            $ref: '#/components/schemas/AlertResponse'

    AlertResponse:
      type: object
      properties:
        id:
          type: string
          format: uuid
        rule_id:
          type: string
          format: uuid
        node_id:
          type: string
          format: uuid
        metric_name:
          type: string
        current_value:
          type: number
        threshold:
          type: number
        severity:
          type: string
        status:
          type: string
        starts_at:
          type: string
          format: date-time

    AlertRuleCreate:
      type: object
      required: [name, metric_name, condition, threshold]
      properties:
        name:
          type: string
        description:
          type: string
        metric_name:
          type: string
        condition:
          type: string
          enum: [gt, lt, gte, lte, eq, neq]
        threshold:
          type: number
        duration_seconds:
          type: integer
        severity:
          type: string
          enum: [info, warning, critical]
        labels:
          type: object
        annotations:
          type: object

    AlertRuleListResponse:
      type: object
      properties:
        rules:
          type: array
          items:
            $ref: '#/components/schemas/AlertRuleResponse'

    AlertRuleResponse:
      type: object
      properties:
        id:
          type: string
          format: uuid
        name:
          type: string
        metric_name:
          type: string
        condition:
          type: string
        threshold:
          type: number
        severity:
          type: string
        is_enabled:
          type: boolean

    SecurityEventListResponse:
      type: object
      properties:
        events:
          type: array
          items:
            $ref: '#/components/schemas/SecurityEventResponse'

    SecurityEventResponse:
      type: object
      properties:
        id:
          type: integer
        event_type:
          type: string
        source_ip:
          type: string
        destination_ip:
          type: string
        severity:
          type: string
        confidence:
          type: number
        detection_method:
          type: string
        detected_at:
          type: string
          format: date-time

    SecurityAlertListResponse:
      type: object
      properties:
        alerts:
          type: array
          items:
            $ref: '#/components/schemas/SecurityAlertResponse'

    SecurityAlertResponse:
      type: object
      properties:
        id:
          type: string
          format: uuid
        title:
          type: string
        severity:
          type: string
        status:
          type: string
        affected_nodes:
          type: array
          items:
            type: string
            format: uuid
        created_at:
          type: string
          format: date-time

    DetectionRuleCreate:
      type: object
      required: [name, query]
      properties:
        name:
          type: string
        description:
          type: string
        rule_type:
          type: string
          enum: [threshold, pattern, behavioral, ml]
        query:
          type: string
        severity:
          type: string
          enum: [low, medium, high, critical]
        mitre_technique:
          type: string

    DiagnosticCheckListResponse:
      type: object
      properties:
        checks:
          type: array
          items:
            $ref: '#/components/schemas/DiagnosticCheckResponse'

    DiagnosticCheckResponse:
      type: object
      properties:
        id:
          type: string
          format: uuid
        name:
          type: string
        display_name:
          type: string
        category:
          type: string
        check_type:
          type: string

    DiagnosticRunCreate:
      type: object
      properties:
        name:
          type: string
        description:
          type: string
        source_node_id:
          type: string
          format: uuid
        target_node_id:
          type: string
          format: uuid
        target_ip:
          type: string
          format: ipv4
        target_port:
          type: integer
        check_ids:
          type: array
          items:
            type: string
            format: uuid

    DiagnosticRunResponse:
      type: object
      properties:
        id:
          type: string
          format: uuid
        status:
          type: string
        created_at:
          type: string
          format: date-time

    DiagnosticRunDetailResponse:
      type: object
      properties:
        id:
          type: string
          format: uuid
        name:
          type: string
        status:
          type: string
        source_node_id:
          type: string
          format: uuid
        target_node_id:
          type: string
          format: uuid
        results:
          type: array
          items:
            $ref: '#/components/schemas/DiagnosticResultResponse'
        started_at:
          type: string
          format: date-time
        completed_at:
          type: string
          format: date-time

    DiagnosticResultResponse:
      type: object
      properties:
        id:
          type: string
          format: uuid
        check_id:
          type: string
          format: uuid
        status:
          type: string
          enum: [pass, fail, warning, skipped]
        output:
          type: string
        evidence:
          type: object
        duration_ms:
          type: integer

    DiagnosticReportResponse:
      type: object
      properties:
        id:
          type: string
          format: uuid
        problem_summary:
          type: string
        root_cause:
          type: string
        evidence:
          type: object
        affected_nodes:
          type: array
          items:
            type: string
            format: uuid
        severity:
          type: string
        recommended_solution:
          type: string
        confidence_score:
          type: number

    ConnectivityTestRequest:
      type: object
      required: [source, target]
      properties:
        source:
          type: string
          format: uuid
        target:
          type: string
          format: uuid
        port:
          type: integer
        protocol:
          type: string
          enum: [tcp, udp, icmp]
          default: tcp

    ConnectivityTestResponse:
      type: object
      properties:
        success:
          type: boolean
        latency_ms:
          type: number
        path:
          type: array
          items:
            type: string
            format: uuid
        hops:
          type: integer
        error:
          type: string

    ConversationListResponse:
      type: object
      properties:
        conversations:
          type: array
          items:
            $ref: '#/components/schemas/ConversationResponse'

    ConversationResponse:
      type: object
      properties:
        id:
          type: string
          format: uuid
        title:
          type: string
        model:
          type: string
        created_at:
          type: string
          format: date-time

    ConversationDetailResponse:
      allOf:
        - $ref: '#/components/schemas/ConversationResponse'
        - type: object
          properties:
            messages:
              type: array
              items:
                $ref: '#/components/schemas/MessageResponse'

    ConversationCreate:
      type: object
      properties:
        title:
          type: string
        model:
          type: string

    MessageCreate:
      type: object
      required: [content]
      properties:
        content:
          type: string

    MessageResponse:
      type: object
      properties:
        id:
          type: string
          format: uuid
        role:
          type: string
          enum: [user, assistant, tool]
        content:
          type: string
        tool_calls:
          type: array
        created_at:
          type: string
          format: date-time

    AIToolListResponse:
      type: object
      properties:
        tools:
          type: array
          items:
            $ref: '#/components/schemas/AIToolResponse'

    AIToolResponse:
      type: object
      properties:
        id:
          type: string
          format: uuid
        name:
          type: string
        description:
          type: string
        parameters_schema:
          type: object
        is_destructive:
          type: boolean
        requires_approval:
          type: boolean
        category:
          type: string

    AutomationJobCreate:
      type: object
      required: [name, job_type]
      properties:
        name:
          type: string
        description:
          type: string
        job_type:
          type: string
          enum: [diagnostic, validation, alert_generation, connectivity_test, report_generation]
        schedule_cron:
          type: string
        parameters:
          type: object
        target_nodes:
          type: array
          items:
            type: string
            format: uuid
        requires_approval:
          type: boolean
        dry_run_by_default:
          type: boolean

    AutomationRunResponse:
      type: object
      properties:
        id:
          type: string
          format: uuid
        job_id:
          type: string
          format: uuid
        status:
          type: string
        dry_run:
          type: boolean
        created_at:
          type: string
          format: date-time

    SimulationTopologyCreate:
      type: object
      required: [name, topology_definition]
      properties:
        name:
          type: string
        description:
          type: string
        topology_definition:
          type: object
        engine:
          type: string
          enum: [docker, mininet]
          default: docker

    ImpairmentCreate:
      type: object
      required: [type, target]
      properties:
        type:
          type: string
          enum: [latency, packet_loss, bandwidth_limit, partition]
        target:
          type: object
          properties:
            node_id:
              type: string
              format: uuid
            interface:
              type: string
        parameters:
          type: object
          properties:
            latency_ms:
              type: integer
            loss_percent:
              type: number
            bandwidth_kbps:
              type: integer

    CloudProviderCreate:
      type: object
      required: [name, provider_type]
      properties:
        name:
          type: string
        provider_type:
          type: string
          enum: [aws, azure, gcp, simulated]
        region:
          type: string
        credentials_ref:
          type: string
        is_simulated:
          type: boolean
        config:
          type: object
```

---

## 3. Development Roadmap

### Phase 1: Foundation (Weeks 1-3) ✓ **CURRENT**
- [x] Architecture document
- [x] System design specification
- [ ] Repository structure with monorepo layout
- [ ] Database schema implementation (SQLAlchemy models + Alembic migrations)
- [ ] Authentication system (JWT RS256, RBAC, MFA)
- [ ] Configuration management (Pydantic Settings)
- [ ] Logging and error handling framework
- [ ] Docker Compose for local development
- [ ] CI/CD pipeline skeleton
- [ ] Basic health checks and readiness probes

### Phase 2: Network Topology & IPAM (Weeks 4-6)
- [ ] Network node CRUD API
- [ ] Connection management API
- [ ] Topology graph computation (Dijkstra, BFS)
- [ ] React Flow frontend integration
- [ ] IPAM networks/subnets CRUD
- [ ] CIDR calculation engine
- [ ] IP allocation/deallocation
- [ ] Subnet utilization visualization
- [ ] Duplicate IP detection
- [ ] Topology filtering and search

### Phase 3: Network Simulation Lab (Weeks 7-9)
- [ ] Docker-based simulation engine
- [ ] Mininet integration for SDN/routing
- [ ] Topology definition schema
- [ ] Simulation deploy/destroy API
- [ ] Network impairment injection (tc/netem)
- [ ] Connectivity testing within simulation
- [ ] Frontend simulation lab UI
- [ ] Pre-built lab templates

### Phase 4: Monitoring & Metrics (Weeks 10-12)
- [ ] Prometheus integration
- [ ] Node Exporter deployment
- [ ] Custom metric collectors (SNMP, API)
- [ ] Grafana dashboard provisioning
- [ ] Alert rule engine
- [ ] Alertmanager integration
- [ ] Real-time WebSocket metrics
- [ ] Historical data retention policies
- [ ] Node health scoring algorithm

### Phase 5: Security Detection Engine (Weeks 13-15)
- [ ] Log ingestion pipeline
- [ ] Rule-based detection engine (Sigma-inspired)
- [ ] Port scan detection
- [ ] Brute force detection
- [ ] Anomalous traffic detection
- [ ] ML-based anomaly detection (Isolation Forest)
- [ ] Security alert correlation
- [ ] MITRE ATT&CK mapping
- [ ] Security dashboard

### Phase 6: Troubleshooting Engine (Weeks 16-18)
- [ ] Diagnostic check framework
- [ ] Built-in checks (ping, traceroute, DNS, port, routing)
- [ ] Diagnostic run orchestration
- [ ] Root cause analysis engine
- [ ] Diagnostic report generation
- [ ] Confidence scoring
- [ ] Integration with topology/IPAM

### Phase 7: AI Network Assistant (Weeks 19-22)
- [ ] LLM integration (OpenAI/Anthropic/local)
- [ ] Tool calling architecture
- [ ] Network-aware tools (topology, IPAM, monitoring, security, diagnostics)
- [ ] Structured output parsing
- [ ] Conversation management
- [ ] Context injection (network state)
- [ ] Approval workflow for destructive tools
- [ ] Streaming responses

### Phase 8: Automation Engine (Weeks 23-25)
- [ ] Job scheduler (cron + event-driven)
- [ ] Approval workflow system
- [ ] Dry-run execution framework
- [ ] Audit trail for all automation
- [ ] Pre-built automation templates
- [ ] Notification system (email, Slack, webhook)

### Phase 9: Cloud Integration & Terraform (Weeks 26-28)
- [ ] Cloud provider adapter interface
- [ ] AWS simulated adapter
- [ ] Real AWS adapter (read-only first)
- [ ] Terraform provider for NetSphere resources
- [ ] Infrastructure drift detection
- [ ] GitOps workflow integration

### Phase 10: Testing, Documentation, Deployment (Weeks 29-32)
- [ ] Unit tests (target >80% coverage)
- [ ] Integration tests
- [ ] API contract tests
- [ ] Network simulation tests
- [ ] Security penetration tests
- [ ] Load testing
- [ ] API documentation (Redoc/Swagger UI)
- [ ] User guides
- [ ] Architecture decision records
- [ ] Production deployment manifests
- [ ] Backup/restore procedures

---

## 4. Security Threat Model

### 4.1 Assets
| Asset | Classification | Impact if Compromised |
|-------|---------------|----------------------|
| User credentials | Critical | Full platform access |
| Network topology data | High | Reconnaissance, attack planning |
| Cloud credentials | Critical | Cloud infrastructure compromise |
| Audit logs | High | Coverup of malicious activity |
| AI conversation history | Medium | Intellectual property, network insights |
| Automation credentials | Critical | Unauthorized infrastructure changes |
| TLS certificates | Critical | MITM, impersonation |

### 4.2 Trust Boundaries

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                            TRUST BOUNDARIES                                 │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                             │
│  INTERNET (Untrusted)                                                       │
│       │                                                                     │
│       ▼                                                                     │
│  ┌─────────────────────┐                                                    │
│  │   WAF / Rate Limit  │ ◄─── Boundary 1: Public → DMZ                    │
│  │   TLS Termination   │                                                    │
│  └──────────┬──────────┘                                                    │
│             │                                                               │
│             ▼                                                               │
│  ┌─────────────────────┐                                                    │
│  │   Frontend (Next.js)│ ◄─── Boundary 2: DMZ → Application               │
│  │   Static Assets     │                                                    │
│  └──────────┬──────────┘                                                    │
│             │                                                               │
│             ▼                                                               │
│  ┌─────────────────────┐                                                    │
│  │   API Gateway /     │ ◄─── Boundary 3: Application → Services          │
│  │   Load Balancer     │                                                    │
│  └──────────┬──────────┘                                                    │
│             │                                                               │
│     ┌───────┼───────┐                                                       │
│     ▼       ▼       ▼                                                       │
│  ┌─────┐ ┌─────┐ ┌─────┐                                                    │
│  │Auth │ │Core │ │Ext  │ ◄─── Boundary 4: Service → Service (mTLS)        │
│  │Svc  │ │API  │ │Svc  │                                                    │
│  └──┬──┘ └──┬──┘ └──┬──┘                                                    │
│     │       │       │                                                       │
│     ▼       ▼       ▼                                                       │
│  ┌─────────────────────────────────────────┐                                │
│  │           Data Layer (Trusted)          │ ◄─── Boundary 5: App → Data   │
│  │  PostgreSQL │ Redis │ Prometheus │ Vault │                                │
│  └─────────────────────────────────────────┘                                │
│                                                                             │
└─────────────────────────────────────────────────────────────────────────────┘
```

### 4.3 Threat Scenarios (STRIDE)

| Threat | Scenario | Mitigation |
|--------|----------|------------|
| **Spoofing** | Attacker impersonates legitimate user | JWT RS256, short expiry, MFA, device fingerprinting |
| **Spoofing** | Attacker impersonates service | mTLS between services, SPIFFE/SPIRE |
| **Tampering** | Modify network topology data | RBAC, audit logs, immutable audit trail, DB constraints |
| **Tampering** | Inject false metrics | Signed metrics, collector authentication |
| **Tampering** | Modify automation jobs | Approval workflow, dry-run, signed job definitions |
| **Repudiation** | Admin denies making changes | Comprehensive audit logging, tamper-evident logs |
| **Information Disclosure** | Network topology exposed | RBAC, field-level encryption, API response filtering |
| **Information Disclosure** | Cloud credentials leaked | Vault integration, short-lived tokens, no hardcoded secrets |
| **Information Disclosure** | AI conversation history | Encryption at rest, access controls, retention policies |
| **Denial of Service** | Flood API endpoints | Rate limiting, WAF, circuit breakers, autoscaling |
| **Denial of Service** | Exhaust simulation resources | Resource quotas, namespace isolation, timeouts |
| **Elevation of Privilege** | Regular user gains admin access | RBAC validation at every endpoint, principle of least privilege |
| **Elevation of Privilege** | AI executes destructive action | Tool approval workflow, human-in-the-loop, sandboxed execution |

### 4.4 Attack Surface Analysis

#### External Attack Surface
- `/auth/*` - Authentication endpoints (rate limited, brute force protection)
- `/api/v1/*` - All API endpoints (JWT required, RBAC enforced)
- WebSocket endpoints (authenticated, rate limited)
- Static assets (public, no auth)

#### Internal Attack Surface
- Service-to-service APIs (mTLS required)
- Database connections (network policies, least privilege users)
- Redis (ACL, no direct external access)
- Prometheus (internal only, no write API exposed)
- Mininet/Docker daemon (root access, isolated network namespace)

### 4.5 Security Controls Matrix

| Control | Implementation | Coverage |
|---------|---------------|----------|
| Authentication | JWT RS256 + Refresh tokens + MFA | All user-facing APIs |
| Authorization | RBAC with resource-level permissions | All endpoints |
| Input Validation | Pydantic models + custom validators | All request bodies |
| Output Encoding | Automatic via FastAPI/Next.js | All responses |
| Rate Limiting | Redis-backed sliding window | Auth, API, WebSocket |
| Encryption in Transit | TLS 1.3 everywhere | All network communication |
| Encryption at Rest | PostgreSQL TDE, Redis TLS, Vault | All sensitive data |
| Secrets Management | HashiCorp Vault (prod), .env (dev) | All credentials |
| Audit Logging | Immutable append-only table | All state changes |
| Vulnerability Scanning | Trivy (container), Dependabot | CI/CD pipeline |
| SAST/DAST | Bandit, Semgrep, OWASP ZAP | CI/CD pipeline |
| Penetration Testing | Annual third-party | Production |

### 4.6 Secure Coding Requirements

1. **Never** execute shell commands with user input
2. **Always** use parameterized queries (SQLAlchemy ORM)
3. **Validate** all inputs at API boundary (Pydantic)
4. **Sanitize** outputs for HTML/JS contexts
5. **Use** allowlists for file operations, commands, network calls
6. **Implement** timeouts on all external calls
7. **Log** security events (auth failures, authorization failures, admin actions)
8. **Rotate** secrets regularly (automated via Vault)
9. **Enforce** least privilege database users per service
10. **Review** all AI tool definitions for destructive potential

### 4.7 Incident Response Playbooks

| Incident Type | Detection | Containment | Eradication | Recovery |
|---------------|-----------|-------------|-------------|----------|
| Credential Compromise | Failed login spike, unusual IP | Revoke sessions, force MFA | Rotate credentials, check audit logs | Restore from clean state |
| SQL Injection Attempt | WAF alerts, DB errors | Block IP, enable strict mode | Patch validation, review code | Verify no data exfiltration |
| Unauthorized Cloud Access | CloudTrail alerts, unusual API calls | Revoke cloud credentials | Rotate keys, review IAM policies | Re-sync cloud state |
| Automation Abuse | Unexpected job runs, approval bypass | Disable automation engine | Audit job definitions, fix RBAC | Re-enable with monitoring |
| Data Exfiltration | Large outbound transfers, unusual queries | Network isolation | Identify source, patch vulnerability | Restore from backup |

---

## 5. Repository Structure

```
netsphere-ai/
├── docs/
│   ├── architecture.md
│   ├── system-design.md
│   ├── api-spec.yaml
│   ├── database-schema.sql
│   ├── development-roadmap.md
│   ├── threat-model.md
│   ├── adr/
│   │   ├── 001-monorepo-structure.md
│   │   ├── 002-tech-stack.md
│   │   ├── 003-auth-strategy.md
│   │   └── 004-database-choice.md
│   └── runbooks/
│       ├── deployment.md
│       ├── backup-restore.md
│       ├── incident-response.md
│       └── scaling.md
├── backend/
│   ├── app/
│   │   ├── __init__.py
│   │   ├── main.py
│   │   ├── core/
│   │   │   ├── __init__.py
│   │   │   ├── config.py
│   │   │   ├── security.py
│   │   │   ├── database.py
│   │   │   ├── logging.py
│   │   │   ├── exceptions.py
│   │   │   └── middleware.py
│   │   ├── models/
│   │   │   ├── __init__.py
│   │   │   ├── user.py
│   │   │   ├── topology.py
│   │   │   ├── ipam.py
│   │   │   ├── monitoring.py
│   │   │   ├── security.py
│   │   │   ├── diagnostics.py
│   │   │   ├── ai.py
│   │   │   ├── automation.py
│   │   │   ├── simulation.py
│   │   │   └── cloud.py
│   │   ├── schemas/
│   │   │   ├── __init__.py
│   │   │   ├── auth.py
│   │   │   ├── topology.py
│   │   │   ├── ipam.py
│   │   │   ├── monitoring.py
│   │   │   ├── security.py
│   │   │   ├── diagnostics.py
│   │   │   ├── ai.py
│   │   │   ├── automation.py
│   │   │   ├── simulation.py
│   │   │   └── cloud.py
│   │   ├── api/
│   │   │   ├── __init__.py
│   │   │   ├── deps.py
│   │   │   ├── v1/
│   │   │   │   ├── __init__.py
│   │   │   │   ├── auth.py
│   │   │   │   ├── topology.py
│   │   │   │   ├── ipam.py
│   │   │   │   ├── monitoring.py
│   │   │   │   ├── security.py
│   │   │   │   ├── diagnostics.py
│   │   │   │   ├── ai.py
│   │   │   │   ├── automation.py
│   │   │   │   ├── simulation.py
│   │   │   │   └── cloud.py
│   │   │   └── websocket.py
│   │   ├── services/
│   │   │   ├── __init__.py
│   │   │   ├── auth.py
│   │   │   ├── topology.py
│   │   │   ├── ipam.py
│   │   │   ├── monitoring.py
│   │   │   ├── security.py
│   │   │   ├── diagnostics.py
│   │   │   ├── ai.py
│   │   │   ├── automation.py
│   │   │   ├── simulation.py
│   │   │   └── cloud/
│   │   │       ├── __init__.py
│   │   │       ├── base.py
│   │   │       ├── aws_simulated.py
│   │   │       └── aws_real.py
│   │   ├── tasks/
│   │   │   ├── __init__.py
│   │   │   ├── celery_app.py
│   │   │   ├── monitoring.py
│   │   │   ├── security.py
│   │   │   └── automation.py
│   │   └── utils/
│   │       ├── __init__.py
│   │       ├── cidr.py
│   │       ├── network.py
│   │       └── validation.py
│   ├── tests/
│   │   ├── __init__.py
│   │   ├── conftest.py
│   │   ├── unit/
│   │   ├── integration/
│   │   └── api/
│   ├── alembic/
│   │   ├── env.py
│   │   ├── script.py.mako
│   │   └── versions/
│   ├── Dockerfile
│   ├── pyproject.toml
│   ├── poetry.lock
│   ├── .env.example
│   └── pytest.ini
├── frontend/
│   ├── src/
│   │   ├── app/
│   │   │   ├── layout.tsx
│   │   │   ├── page.tsx
│   │   │   ├── globals.css
│   │   │   ├── (dashboard)/
│   │   │   │   ├── layout.tsx
│   │   │   │   ├── page.tsx
│   │   │   │   ├── topology/
│   │   │   │   ├── ipam/
│   │   │   │   ├── monitoring/
│   │   │   │   ├── security/
│   │   │   │   ├── diagnostics/
│   │   │   │   ├── ai-assistant/
│   │   │   │   ├── automation/
│   │   │   │   ├── simulation/
│   │   │   │   └── cloud/
│   │   │   ├── (auth)/
│   │   │   │   ├── login/
│   │   │   │   ├── register/
│   │   │   │   └── mfa/
│   │   │   └── api/
│   │   ├── components/
│   │   │   ├── ui/
│   │   │   ├── topology/
│   │   │   ├── ipam/
│   │   │   ├── monitoring/
│   │   │   ├── security/
│   │   │   ├── diagnostics/
│   │   │   ├── ai/
│   │   │   ├── automation/
│   │   │   └── simulation/
│   │   ├── lib/
│   │   │   ├── api.ts
│   │   │   ├── auth.ts
│   │   │   ├── websocket.ts
│   │   │   └── utils.ts
│   │   ├── hooks/
│   │   ├── stores/
│   │   ├── types/
│   │   └── styles/
│   ├── public/
│   ├── Dockerfile
│   ├── package.json
│   ├── tsconfig.json
│   ├── tailwind.config.ts
│   ├── next.config.js
│   └── .env.example
├── infrastructure/
│   ├── docker-compose.yml
│   ├── docker-compose.prod.yml
│   ├── docker-compose.monitoring.yml
│   ├── nginx/
│   │   ├── nginx.conf
│   │   └── conf.d/
│   ├── prometheus/
│   │   ├── prometheus.yml
│   │   ├── rules/
│   │   └── alerts/
│   ├── grafana/
│   │   ├── dashboards/
│   │   └── datasources/
│   ├── alertmanager/
│   │   └── alertmanager.yml
│   ├── vault/
│   │   └── policies/
│   ├── kubernetes/
│   │   ├── base/
│   │   ├── overlays/
│   │   │   ├── dev/
│   │   │   ├── staging/
│   │   │   └── prod/
│   │   └── helm/
│   └── terraform/
│       ├── modules/
│       │   ├── vpc/
│       │   ├── ecs/
│       │   ├── rds/
│       │   ├── elasticache/
│       │   └── monitoring/
│       ├── environments/
│       │   ├── dev/
│       │   ├── staging/
│       │   └── prod/
│       └── provider.tf
├── simulation/
│   ├── docker/
│   │   ├── Dockerfile.router
│   │   ├── Dockerfile.switch
│   │   ├── Dockerfile.host
│   │   ├── docker-compose.template.yml
│   │   └── scripts/
│   │       ├── setup_network.sh
│   │       ├── inject_impairment.sh
│   │       └── test_connectivity.sh
│   ├── mininet/
│   │   ├── topologies/
│   │   │   ├── basic.py
│   │   │   ├── datacenter.py
│   │   │   └── campus.py
│   │   ├── controllers/
│   │   │   └── ryu_controller.py
│   │   └── scripts/
│   │       ├── run_topology.py
│   │       └── inject_fault.py
│   └── templates/
│       ├── frr.conf.j2
│       ├── bird.conf.j2
│       └── iptables.rules.j2
├── scripts/
│   ├── dev-setup.sh
│   ├── db-migrate.sh
│   ├── db-seed.py
│   ├── run-tests.sh
│   ├── build-all.sh
│   └── deploy.sh
├── .github/
│   ├── workflows/
│   │   ├── ci.yml
│   │   ├── cd.yml
│   │   ├── security.yml
│   │   └── dependency-update.yml
│   ├── ISSUE_TEMPLATE/
│   └── PULL_REQUEST_TEMPLATE.md
├── .gitignore
├── .dockerignore
├── Makefile
├── README.md
├── CONTRIBUTING.md
├── LICENSE
└── SECURITY.md
```

---
*Document Version: 1.0*
*Last Updated: 2026-11-22*