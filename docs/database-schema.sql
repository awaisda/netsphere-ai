-- NetSphere AI Database Schema
-- PostgreSQL 15+ with UUID, INET, CIDR, JSONB support
-- Run with: psql -d netsphere -f database-schema.sql

-- Enable required extensions
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS "pgcrypto";
CREATE EXTENSION IF NOT EXISTS "btree_gin";
CREATE EXTENSION IF NOT EXISTS "btree_gist";

-- ============================================================================
-- USERS & AUTHENTICATION
-- ============================================================================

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

CREATE INDEX idx_users_email ON users(email);
CREATE INDEX idx_users_username ON users(username);
CREATE INDEX idx_users_active ON users(is_active) WHERE is_active = TRUE;

CREATE TABLE roles (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(50) UNIQUE NOT NULL,
    description TEXT,
    permissions JSONB NOT NULL DEFAULT '{}',
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE user_roles (
    user_id UUID REFERENCES users(id) ON DELETE CASCADE,
    role_id UUID REFERENCES roles(id) ON DELETE CASCADE,
    assigned_by UUID REFERENCES users(id),
    assigned_at TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (user_id, role_id)
);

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

CREATE INDEX idx_api_keys_user ON api_keys(user_id);
CREATE INDEX idx_api_keys_prefix ON api_keys(key_prefix);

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

CREATE INDEX idx_sessions_user ON sessions(user_id);
CREATE INDEX idx_sessions_expires ON sessions(expires_at) WHERE revoked_at IS NULL;

-- ============================================================================
-- NETWORK TOPOLOGY
-- ============================================================================

CREATE TABLE network_nodes (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(200) NOT NULL,
    node_type VARCHAR(50) NOT NULL,
    vendor VARCHAR(100),
    model VARCHAR(100),
    os_version VARCHAR(100),
    management_ip INET,
    location VARCHAR(200),
    rack VARCHAR(50),
    status VARCHAR(20) DEFAULT 'unknown',
    metadata JSONB DEFAULT '{}',
    labels JSONB DEFAULT '[]',
    created_by UUID REFERENCES users(id),
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_network_nodes_type ON network_nodes(node_type);
CREATE INDEX idx_network_nodes_status ON network_nodes(status);
CREATE INDEX idx_network_nodes_labels ON network_nodes USING GIN (labels);
CREATE INDEX idx_network_nodes_mgmt_ip ON network_nodes(management_ip);

CREATE TABLE network_connections (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    source_node_id UUID REFERENCES network_nodes(id) ON DELETE CASCADE,
    target_node_id UUID REFERENCES network_nodes(id) ON DELETE CASCADE,
    source_interface VARCHAR(100),
    target_interface VARCHAR(100),
    connection_type VARCHAR(50),
    bandwidth_mbps INTEGER,
    latency_ms DECIMAL(10,3),
    status VARCHAR(20) DEFAULT 'up',
    metadata JSONB DEFAULT '{}',
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    CONSTRAINT no_self_loop CHECK (source_node_id != target_node_id)
);

CREATE INDEX idx_network_connections_source ON network_connections(source_node_id);
CREATE INDEX idx_network_connections_target ON network_connections(target_node_id);
CREATE INDEX idx_network_connections_status ON network_connections(status);

CREATE TABLE node_status_history (
    id BIGSERIAL PRIMARY KEY,
    node_id UUID REFERENCES network_nodes(id) ON DELETE CASCADE,
    status VARCHAR(20) NOT NULL,
    checked_at TIMESTAMPTZ DEFAULT NOW(),
    response_time_ms DECIMAL(10,3),
    error_message TEXT
);

CREATE INDEX idx_node_status_history_node_time ON node_status_history(node_id, checked_at DESC);
CREATE INDEX idx_node_status_history_status ON node_status_history(status);

-- ============================================================================
-- IP ADDRESS MANAGEMENT (IPAM)
-- ============================================================================

CREATE TABLE ip_networks (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(200) NOT NULL,
    cidr CIDR NOT NULL,
    version INTEGER NOT NULL CHECK (version IN (4, 6)),
    description TEXT,
    vlan_id INTEGER,
    vrf_name VARCHAR(100),
    tenant_id UUID,
    created_by UUID REFERENCES users(id),
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_ip_networks_cidr ON ip_networks USING GIST (cidr inet_ops);
CREATE INDEX idx_ip_networks_version ON ip_networks(version);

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
    purpose VARCHAR(100),
    description TEXT,
    is_reserved BOOLEAN DEFAULT FALSE,
    created_by UUID REFERENCES users(id),
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_subnets_network ON subnets(network_id);
CREATE INDEX idx_subnets_parent ON subnets(parent_subnet_id);
CREATE INDEX idx_subnets_cidr ON subnets USING GIST (cidr inet_ops);
CREATE INDEX idx_subnets_purpose ON subnets(purpose);

CREATE TABLE ip_addresses (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    subnet_id UUID REFERENCES subnets(id) ON DELETE CASCADE,
    ip_address INET NOT NULL,
    version INTEGER NOT NULL CHECK (version IN (4, 6)),
    status VARCHAR(20) DEFAULT 'available',
    allocation_type VARCHAR(20),
    hostname VARCHAR(255),
    mac_address MACADDR,
    node_id UUID REFERENCES network_nodes(id) ON DELETE SET NULL,
    description TEXT,
    allocated_by UUID REFERENCES users(id),
    allocated_at TIMESTAMPTZ,
    expires_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE (subnet_id, ip_address)
);

CREATE INDEX idx_ip_addresses_subnet ON ip_addresses(subnet_id);
CREATE INDEX idx_ip_addresses_ip ON ip_addresses(ip_address);
CREATE INDEX idx_ip_addresses_status ON ip_addresses(status);
CREATE INDEX idx_ip_addresses_node ON ip_addresses(node_id);
CREATE INDEX idx_ip_addresses_mac ON ip_addresses(mac_address);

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

CREATE INDEX idx_ip_reservations_subnet ON ip_reservations(subnet_id);
CREATE INDEX idx_ip_reservations_expires ON ip_reservations(expires_at) WHERE expires_at IS NOT NULL;

-- Materialized view for subnet utilization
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

-- Function to refresh materialized view
CREATE OR REPLACE FUNCTION refresh_subnet_utilization()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    REFRESH MATERIALIZED VIEW CONCURRENTLY subnet_utilization;
    RETURN NULL;
END $$;

-- Triggers to auto-refresh on IP changes
CREATE TRIGGER trigger_refresh_subnet_utilization_insert
    AFTER INSERT ON ip_addresses
    FOR EACH STATEMENT EXECUTE FUNCTION refresh_subnet_utilization();

CREATE TRIGGER trigger_refresh_subnet_utilization_update
    AFTER UPDATE ON ip_addresses
    FOR EACH STATEMENT EXECUTE FUNCTION refresh_subnet_utilization();

CREATE TRIGGER trigger_refresh_subnet_utilization_delete
    AFTER DELETE ON ip_addresses
    FOR EACH STATEMENT EXECUTE FUNCTION refresh_subnet_utilization();

-- ============================================================================
-- MONITORING & METRICS
-- ============================================================================

CREATE TABLE metric_definitions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(100) UNIQUE NOT NULL,
    display_name VARCHAR(200),
    unit VARCHAR(50),
    metric_type VARCHAR(20),
    description TEXT,
    retention_days INTEGER DEFAULT 30,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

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
CREATE INDEX idx_device_metrics_labels ON device_metrics USING GIN (labels);

CREATE TABLE alert_rules (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(200) NOT NULL,
    description TEXT,
    metric_name VARCHAR(100) NOT NULL,
    condition VARCHAR(20) NOT NULL,
    threshold DECIMAL(20,6) NOT NULL,
    duration_seconds INTEGER DEFAULT 60,
    severity VARCHAR(20) DEFAULT 'warning',
    labels JSONB DEFAULT '{}',
    annotations JSONB DEFAULT '{}',
    is_enabled BOOLEAN DEFAULT TRUE,
    created_by UUID REFERENCES users(id),
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_alert_rules_enabled ON alert_rules(is_enabled) WHERE is_enabled = TRUE;

CREATE TABLE alerts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    rule_id UUID REFERENCES alert_rules(id) ON DELETE SET NULL,
    node_id UUID REFERENCES network_nodes(id) ON DELETE SET NULL,
    metric_name VARCHAR(100),
    current_value DECIMAL(20,6),
    threshold DECIMAL(20,6),
    severity VARCHAR(20) NOT NULL,
    status VARCHAR(20) DEFAULT 'firing',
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
CREATE INDEX idx_alerts_severity ON alerts(severity);

-- ============================================================================
-- SECURITY
-- ============================================================================

CREATE TABLE security_events (
    id BIGSERIAL PRIMARY KEY,
    event_type VARCHAR(100) NOT NULL,
    source_ip INET,
    destination_ip INET,
    source_port INTEGER,
    destination_port INTEGER,
    protocol VARCHAR(20),
    severity VARCHAR(20) DEFAULT 'medium',
    confidence DECIMAL(5,2) DEFAULT 50.0,
    detection_method VARCHAR(50),
    rule_id UUID,
    raw_log JSONB,
    enriched_data JSONB DEFAULT '{}',
    node_id UUID REFERENCES network_nodes(id) ON DELETE SET NULL,
    detected_at TIMESTAMPTZ DEFAULT NOW(),
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_security_events_type_time ON security_events(event_type, detected_at DESC);
CREATE INDEX idx_security_events_source_ip ON security_events(source_ip);
CREATE INDEX idx_security_events_dest_ip ON security_events(destination_ip);
CREATE INDEX idx_security_events_severity_time ON security_events(severity, detected_at DESC);
CREATE INDEX idx_security_events_node_time ON security_events(node_id, detected_at DESC);

CREATE TABLE detection_rules (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(200) NOT NULL,
    description TEXT,
    rule_type VARCHAR(50),
    query TEXT NOT NULL,
    severity VARCHAR(20) DEFAULT 'medium',
    mitre_technique VARCHAR(50),
    is_enabled BOOLEAN DEFAULT TRUE,
    created_by UUID REFERENCES users(id),
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_detection_rules_enabled ON detection_rules(is_enabled) WHERE is_enabled = TRUE;

CREATE TABLE security_alerts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    title VARCHAR(300) NOT NULL,
    description TEXT,
    severity VARCHAR(20) NOT NULL,
    status VARCHAR(20) DEFAULT 'open',
    source_events BIGINT[] NOT NULL,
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
CREATE INDEX idx_security_alerts_assigned ON security_alerts(assigned_to);

-- ============================================================================
-- TROUBLESHOOTING & DIAGNOSTICS
-- ============================================================================

CREATE TABLE diagnostic_checks (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(100) UNIQUE NOT NULL,
    display_name VARCHAR(200),
    category VARCHAR(50),
    description TEXT,
    check_type VARCHAR(50),
    parameters JSONB DEFAULT '{}',
    timeout_seconds INTEGER DEFAULT 30,
    is_enabled BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_diagnostic_checks_category ON diagnostic_checks(category);
CREATE INDEX idx_diagnostic_checks_enabled ON diagnostic_checks(is_enabled) WHERE is_enabled = TRUE;

CREATE TABLE diagnostic_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(200),
    description TEXT,
    source_node_id UUID REFERENCES network_nodes(id),
    target_node_id UUID REFERENCES network_nodes(id),
    target_ip INET,
    target_port INTEGER,
    status VARCHAR(20) DEFAULT 'pending',
    initiated_by UUID REFERENCES users(id),
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_diagnostic_runs_status ON diagnostic_runs(status);
CREATE INDEX idx_diagnostic_runs_initiated ON diagnostic_runs(initiated_by);
CREATE INDEX idx_diagnostic_runs_time ON diagnostic_runs(created_at DESC);

CREATE TABLE diagnostic_results (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id UUID REFERENCES diagnostic_runs(id) ON DELETE CASCADE,
    check_id UUID REFERENCES diagnostic_checks(id) ON DELETE CASCADE,
    status VARCHAR(20),
    output TEXT,
    evidence JSONB DEFAULT '{}',
    duration_ms INTEGER,
    executed_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_diagnostic_results_run ON diagnostic_results(run_id);
CREATE INDEX idx_diagnostic_results_check ON diagnostic_results(check_id);

CREATE TABLE diagnostic_reports (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id UUID REFERENCES diagnostic_runs(id) ON DELETE CASCADE,
    problem_summary TEXT NOT NULL,
    root_cause TEXT,
    evidence JSONB DEFAULT '{}',
    affected_nodes UUID[],
    severity VARCHAR(20),
    recommended_solution TEXT,
    confidence_score DECIMAL(5,2),
    generated_by VARCHAR(50),
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_diagnostic_reports_run ON diagnostic_reports(run_id);
CREATE INDEX idx_diagnostic_reports_severity ON diagnostic_reports(severity);

-- ============================================================================
-- AI ASSISTANT
-- ============================================================================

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

CREATE INDEX idx_ai_conversations_user ON ai_conversations(user_id);
CREATE INDEX idx_ai_conversations_updated ON ai_conversations(updated_at DESC);

CREATE TABLE ai_messages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id UUID REFERENCES ai_conversations(id) ON DELETE CASCADE,
    role VARCHAR(20) NOT NULL,
    content TEXT,
    tool_calls JSONB DEFAULT '[]',
    tool_results JSONB DEFAULT '[]',
    tokens_used INTEGER,
    model VARCHAR(100),
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_ai_messages_conv_time ON ai_messages(conversation_id, created_at);

CREATE TABLE ai_tools (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(100) UNIQUE NOT NULL,
    description TEXT NOT NULL,
    parameters_schema JSONB NOT NULL,
    return_schema JSONB,
    is_destructive BOOLEAN DEFAULT FALSE,
    requires_approval BOOLEAN DEFAULT FALSE,
    category VARCHAR(50),
    is_enabled BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_ai_tools_category ON ai_tools(category);
CREATE INDEX idx_ai_tools_enabled ON ai_tools(is_enabled) WHERE is_enabled = TRUE;

-- ============================================================================
-- AUTOMATION
-- ============================================================================

CREATE TABLE automation_jobs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(200) NOT NULL,
    description TEXT,
    job_type VARCHAR(50),
    schedule_cron VARCHAR(100),
    parameters JSONB DEFAULT '{}',
    target_nodes UUID[],
    is_enabled BOOLEAN DEFAULT TRUE,
    requires_approval BOOLEAN DEFAULT FALSE,
    dry_run_by_default BOOLEAN DEFAULT TRUE,
    created_by UUID REFERENCES users(id),
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_automation_jobs_enabled ON automation_jobs(is_enabled) WHERE is_enabled = TRUE;
CREATE INDEX idx_automation_jobs_schedule ON automation_jobs(schedule_cron) WHERE schedule_cron IS NOT NULL;

CREATE TABLE automation_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    job_id UUID REFERENCES automation_jobs(id) ON DELETE CASCADE,
    status VARCHAR(20) DEFAULT 'pending',
    trigger_type VARCHAR(20),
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

CREATE INDEX idx_automation_runs_job ON automation_runs(job_id);
CREATE INDEX idx_automation_runs_status ON automation_runs(status);
CREATE INDEX idx_automation_runs_time ON automation_runs(created_at DESC);

CREATE TABLE approval_requests (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id UUID REFERENCES automation_runs(id) ON DELETE CASCADE,
    requested_by UUID REFERENCES users(id),
    approvers UUID[] NOT NULL,
    approval_type VARCHAR(20),
    status VARCHAR(20) DEFAULT 'pending',
    expires_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    resolved_at TIMESTAMPTZ
);

CREATE INDEX idx_approval_requests_run ON approval_requests(run_id);
CREATE INDEX idx_approval_requests_status ON approval_requests(status);

-- ============================================================================
-- AUDIT & CLOUD INTEGRATION
-- ============================================================================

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
    status VARCHAR(20),
    error_message TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_audit_logs_user_time ON audit_logs(user_id, created_at DESC);
CREATE INDEX idx_audit_logs_resource_time ON audit_logs(resource_type, resource_id, created_at DESC);
CREATE INDEX idx_audit_logs_action_time ON audit_logs(action, created_at DESC);
CREATE INDEX idx_audit_logs_request ON audit_logs(request_id);

CREATE TABLE cloud_providers (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(100) NOT NULL,
    provider_type VARCHAR(50) NOT NULL,
    region VARCHAR(100),
    credentials_ref VARCHAR(200),
    is_simulated BOOLEAN DEFAULT FALSE,
    is_active BOOLEAN DEFAULT TRUE,
    config JSONB DEFAULT '{}',
    created_by UUID REFERENCES users(id),
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_cloud_providers_type ON cloud_providers(provider_type);
CREATE INDEX idx_cloud_providers_active ON cloud_providers(is_active) WHERE is_active = TRUE;

CREATE TABLE cloud_resources (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    provider_id UUID REFERENCES cloud_providers(id) ON DELETE CASCADE,
    resource_type VARCHAR(100) NOT NULL,
    resource_id VARCHAR(200) NOT NULL,
    name VARCHAR(200),
    region VARCHAR(100),
    properties JSONB DEFAULT '{}',
    tags JSONB DEFAULT '{}',
    node_id UUID REFERENCES network_nodes(id) ON DELETE SET NULL,
    last_synced_at TIMESTAMPTZ DEFAULT NOW(),
    created_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE (provider_id, resource_type, resource_id)
);

CREATE INDEX idx_cloud_resources_provider ON cloud_resources(provider_id);
CREATE INDEX idx_cloud_resources_type ON cloud_resources(resource_type);
CREATE INDEX idx_cloud_resources_node ON cloud_resources(node_id);

-- ============================================================================
-- DEFAULT DATA & FUNCTIONS
-- ============================================================================

-- Insert default roles
INSERT INTO roles (name, description, permissions) VALUES
('admin', 'Full system access', '{"*": ["*"]}'),
('network_engineer', 'Network topology, IPAM, monitoring, diagnostics', '{"topology": ["read", "write"], "ipam": ["read", "write"], "monitoring": ["read", "write"], "diagnostics": ["read", "write"], "security": ["read"], "simulation": ["read", "write"], "automation": ["read", "write"]}'),
('security_analyst', 'Security monitoring, alerts, investigations', '{"security": ["read", "write"], "monitoring": ["read"], "topology": ["read"], "diagnostics": ["read"]}'),
('operator', 'Read-only access to monitoring and topology', '{"topology": ["read"], "ipam": ["read"], "monitoring": ["read"], "security": ["read"], "diagnostics": ["read"]}'),
('viewer', 'Dashboard view only', '{"topology": ["read"], "monitoring": ["read"]}')
ON CONFLICT (name) DO NOTHING;

-- Insert default metric definitions
INSERT INTO metric_definitions (name, display_name, unit, metric_type, description) VALUES
('cpu_usage', 'CPU Usage', 'percent', 'gauge', 'CPU utilization percentage'),
('memory_usage', 'Memory Usage', 'percent', 'gauge', 'Memory utilization percentage'),
('disk_usage', 'Disk Usage', 'percent', 'gauge', 'Disk utilization percentage'),
('network_in', 'Network In', 'bytes/sec', 'counter', 'Inbound network traffic'),
('network_out', 'Network Out', 'bytes/sec', 'counter', 'Outbound network traffic'),
('latency', 'Latency', 'ms', 'gauge', 'Network latency'),
('packet_loss', 'Packet Loss', 'percent', 'gauge', 'Packet loss percentage'),
('interface_errors', 'Interface Errors', 'count', 'counter', 'Network interface errors'),
('connections_active', 'Active Connections', 'count', 'gauge', 'Number of active connections'),
('bgp_peers_up', 'BGP Peers Up', 'count', 'gauge', 'Number of established BGP peers'),
('ospf_neighbors', 'OSPF Neighbors', 'count', 'gauge', 'Number of OSPF neighbors')
ON CONFLICT (name) DO NOTHING;

-- Insert default diagnostic checks
INSERT INTO diagnostic_checks (name, display_name, category, description, check_type, parameters) VALUES
('ping', 'Ping Test', 'connectivity', 'ICMP echo request to test reachability', 'ping', '{"count": 3, "timeout": 5}'),
('traceroute', 'Traceroute', 'connectivity', 'Trace network path to destination', 'traceroute', '{"max_hops": 30, "timeout": 5}'),
('dns_lookup', 'DNS Lookup', 'dns', 'Resolve hostname to IP address', 'dns_lookup', '{"record_type": "A"}'),
('port_check', 'Port Check', 'connectivity', 'Test TCP/UDP port connectivity', 'port_check', '{"protocol": "tcp", "timeout": 5}'),
('routing_table', 'Routing Table Check', 'routing', 'Verify routing table entries', 'api', '{}'),
('bgp_status', 'BGP Peer Status', 'routing', 'Check BGP peer establishment', 'api', '{}'),
('interface_status', 'Interface Status', 'connectivity', 'Check network interface status', 'api', '{}'),
('mtu_test', 'MTU Test', 'performance', 'Test maximum transmission unit', 'ping', '{"df_bit": true}'),
('bandwidth_test', 'Bandwidth Test', 'performance', 'Measure available bandwidth', 'iperf3', '{"duration": 10}'),
('firewall_rules', 'Firewall Rule Check', 'firewall', 'Verify firewall rule configuration', 'api', '{}')
ON CONFLICT (name) DO NOTHING;

-- Insert default AI tools
INSERT INTO ai_tools (name, description, parameters_schema, return_schema, is_destructive, requires_approval, category) VALUES
('get_topology', 'Get current network topology graph', '{"type": "object", "properties": {"filters": {"type": "object"}}}', '{"type": "object"}', false, false, 'topology'),
('get_node_details', 'Get detailed information about a network node', '{"type": "object", "properties": {"node_id": {"type": "string", "format": "uuid"}}, "required": ["node_id"]}', '{"type": "object"}', false, false, 'topology'),
('find_path', 'Find network path between two nodes', '{"type": "object", "properties": {"source_id": {"type": "string", "format": "uuid"}, "target_id": {"type": "string", "format": "uuid"}}, "required": ["source_id", "target_id"]}', '{"type": "object"}', false, false, 'topology'),
('get_ipam_networks', 'List IP networks and subnets', '{"type": "object", "properties": {"network_id": {"type": "string", "format": "uuid"}}}', '{"type": "object"}', false, false, 'ipam'),
('get_subnet_utilization', 'Get subnet utilization statistics', '{"type": "object", "properties": {"subnet_id": {"type": "string", "format": "uuid"}}, "required": ["subnet_id"]}', '{"type": "object"}', false, false, 'ipam'),
('allocate_ip', 'Allocate an IP address in a subnet', '{"type": "object", "properties": {"subnet_id": {"type": "string", "format": "uuid"}, "ip_address": {"type": "string"}, "hostname": {"type": "string"}}, "required": ["subnet_id"]}', '{"type": "object"}', true, true, 'ipam'),
('get_metrics', 'Query monitoring metrics', '{"type": "object", "properties": {"node_ids": {"type": "array", "items": {"type": "string", "format": "uuid"}}, "metric_names": {"type": "array", "items": {"type": "string"}}, "start": {"type": "string", "format": "date-time"}, "end": {"type": "string", "format": "date-time"}}, "required": ["start", "end"]}', '{"type": "object"}', false, false, 'monitoring'),
('get_alerts', 'Get active alerts', '{"type": "object", "properties": {"status": {"type": "array", "items": {"type": "string"}}, "severity": {"type": "array", "items": {"type": "string"}}}}', '{"type": "object"}', false, false, 'monitoring'),
('get_security_events', 'Query security events', '{"type": "object", "properties": {"event_type": {"type": "string"}, "severity": {"type": "array", "items": {"type": "string"}}, "start": {"type": "string", "format": "date-time"}, "end": {"type": "string", "format": "date-time"}}}', '{"type": "object"}', false, false, 'security'),
('get_security_alerts', 'Get security alerts', '{"type": "object", "properties": {"status": {"type": "array", "items": {"type": "string"}}, "severity": {"type": "array", "items": {"type": "string"}}}}', '{"type": "object"}', false, false, 'security'),
('run_diagnostics', 'Run diagnostic checks', '{"type": "object", "properties": {"source_node_id": {"type": "string", "format": "uuid"}, "target_node_id": {"type": "string", "format": "uuid"}, "check_ids": {"type": "array", "items": {"type": "string", "format": "uuid"}}}, "required": ["source_node_id", "target_node_id"]}', '{"type": "object"}', false, false, 'diagnostics'),
('test_connectivity', 'Test connectivity between two nodes', '{"type": "object", "properties": {"source_id": {"type": "string", "format": "uuid"}, "target_id": {"type": "string", "format": "uuid"}, "port": {"type": "integer"}, "protocol": {"type": "string", "enum": ["tcp", "udp", "icmp"]}}, "required": ["source_id", "target_id"]}', '{"type": "object"}', false, false, 'diagnostics'),
('get_cloud_resources', 'List cloud resources from provider', '{"type": "object", "properties": {"provider_id": {"type": "string", "format": "uuid"}, "resource_type": {"type": "string"}}, "required": ["provider_id"]}', '{"type": "object"}', false, false, 'cloud'),
('create_automation_job', 'Create an automation job', '{"type": "object", "properties": {"name": {"type": "string"}, "job_type": {"type": "string"}, "parameters": {"type": "object"}, "schedule_cron": {"type": "string"}}, "required": ["name", "job_type"]}', '{"type": "object"}', true, true, 'automation')
ON CONFLICT (name) DO NOTHING;

-- ============================================================================
-- HELPER FUNCTIONS
-- ============================================================================

-- Function to calculate CIDR details
CREATE OR REPLACE FUNCTION calculate_cidr_details(p_cidr CIDR)
RETURNS TABLE (
    network_address INET,
    broadcast_address INET,
    first_host INET,
    last_host INET,
    total_hosts BIGINT,
    usable_hosts BIGINT,
    subnet_mask INET,
    wildcard_mask INET
) LANGUAGE plpgsql AS $$
DECLARE
    v_version INTEGER;
    v_prefixlen INTEGER;
    v_netmask INET;
    v_wildcard INET;
BEGIN
    v_version := CASE WHEN p_cidr >>= '::/0'::cidr THEN 6 ELSE 4 END;
    v_prefixlen := masklen(p_cidr);
    
    IF v_version = 4 THEN
        v_netmask := (('255.255.255.255'::inet << (32 - v_prefixlen)) & '255.255.255.255'::inet);
        v_wildcard := ('255.255.255.255'::inet - v_netmask);
        RETURN QUERY SELECT
            (p_cidr & v_netmask)::inet AS network_address,
            ((p_cidr & v_netmask) | v_wildcard)::inet AS broadcast_address,
            ((p_cidr & v_netmask) + 1)::inet AS first_host,
            (((p_cidr & v_netmask) | v_wildcard) - 1)::inet AS last_host,
            (2 ^ (32 - v_prefixlen))::bigint AS total_hosts,
            (2 ^ (32 - v_prefixlen) - 2)::bigint AS usable_hosts,
            v_netmask,
            v_wildcard;
    ELSE
        -- IPv6 simplified
        RETURN QUERY SELECT
            (p_cidr)::inet AS network_address,
            NULL::inet AS broadcast_address,
            NULL::inet AS first_host,
            NULL::inet AS last_host,
            (2 ^ (128 - v_prefixlen))::bigint AS total_hosts,
            (2 ^ (128 - v_prefixlen))::bigint AS usable_hosts,
            NULL::inet AS subnet_mask,
            NULL::inet AS wildcard_mask;
    END IF;
END $$;

-- Function to check IP conflicts
CREATE OR REPLACE FUNCTION check_ip_conflict(p_subnet_id UUID, p_ip INET)
RETURNS BOOLEAN LANGUAGE plpgsql AS $$
BEGIN
    RETURN EXISTS (
        SELECT 1 FROM ip_addresses
        WHERE subnet_id = p_subnet_id AND ip_address = p_ip AND status != 'available'
    );
END $$;

-- Function to get next available IP in subnet
CREATE OR REPLACE FUNCTION get_next_available_ip(p_subnet_id UUID)
RETURNS INET LANGUAGE plpgsql AS $$
DECLARE
    v_subnet CIDR;
    v_network INET;
    v_broadcast INET;
    v_candidate INET;
BEGIN
    SELECT cidr INTO v_subnet FROM subnets WHERE id = p_subnet_id;
    
    SELECT network_address, broadcast_address 
    INTO v_network, v_broadcast
    FROM calculate_cidr_details(v_subnet);
    
    FOR v_candidate IN SELECT (v_network + generate_series(1, 254))::inet
    LOOP
        IF NOT EXISTS (SELECT 1 FROM ip_addresses WHERE subnet_id = p_subnet_id AND ip_address = v_candidate) THEN
            RETURN v_candidate;
        END IF;
    END LOOP;
    
    RETURN NULL;
END $$;

-- Trigger function for updated_at
CREATE OR REPLACE FUNCTION update_updated_at_column()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END $$;

-- Apply updated_at triggers
CREATE TRIGGER update_users_updated_at BEFORE UPDATE ON users FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();
CREATE TRIGGER update_network_nodes_updated_at BEFORE UPDATE ON network_nodes FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();
CREATE TRIGGER update_network_connections_updated_at BEFORE UPDATE ON network_connections FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();
CREATE TRIGGER update_ip_networks_updated_at BEFORE UPDATE ON ip_networks FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();
CREATE TRIGGER update_subnets_updated_at BEFORE UPDATE ON subnets FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();
CREATE TRIGGER update_ip_addresses_updated_at BEFORE UPDATE ON ip_addresses FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();
CREATE TRIGGER update_alert_rules_updated_at BEFORE UPDATE ON alert_rules FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();
CREATE TRIGGER update_detection_rules_updated_at BEFORE UPDATE ON detection_rules FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();
CREATE TRIGGER update_cloud_providers_updated_at BEFORE UPDATE ON cloud_providers FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();
CREATE TRIGGER update_automation_jobs_updated_at BEFORE UPDATE ON automation_jobs FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();
CREATE TRIGGER update_ai_conversations_updated_at BEFORE UPDATE ON ai_conversations FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

-- ============================================================================
-- ROW LEVEL SECURITY (RLS) POLICIES
-- ============================================================================

-- Enable RLS on sensitive tables
ALTER TABLE users ENABLE ROW LEVEL SECURITY;
ALTER TABLE network_nodes ENABLE ROW LEVEL SECURITY;
ALTER TABLE ip_networks ENABLE ROW LEVEL SECURITY;
ALTER TABLE subnets ENABLE ROW LEVEL SECURITY;
ALTER TABLE ip_addresses ENABLE ROW LEVEL SECURITY;
ALTER TABLE alerts ENABLE ROW LEVEL SECURITY;
ALTER TABLE security_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE security_alerts ENABLE ROW LEVEL SECURITY;
ALTER TABLE diagnostic_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE ai_conversations ENABLE ROW LEVEL SECURITY;
ALTER TABLE automation_jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE cloud_providers ENABLE ROW LEVEL SECURITY;

-- Users can see their own data
CREATE POLICY users_own_data ON users FOR ALL USING (id = current_user_id());
CREATE POLICY ai_conversations_own ON ai_conversations FOR ALL USING (user_id = current_user_id());
CREATE POLICY automation_jobs_own ON automation_jobs FOR ALL USING (created_by = current_user_id());

-- Admins see everything (using role check function)
CREATE POLICY admin_all ON users FOR ALL USING (has_role('admin'));
CREATE POLICY admin_topology ON network_nodes FOR ALL USING (has_role('admin'));
CREATE POLICY admin_ipam ON ip_networks FOR ALL USING (has_role('admin'));
CREATE POLICY admin_subnets ON subnets FOR ALL USING (has_role('admin'));
CREATE POLICY admin_ips ON ip_addresses FOR ALL USING (has_role('admin'));
CREATE POLICY admin_alerts ON alerts FOR ALL USING (has_role('admin'));
CREATE POLICY admin_security ON security_events FOR ALL USING (has_role('admin'));
CREATE POLICY admin_sec_alerts ON security_alerts FOR ALL USING (has_role('admin'));
CREATE POLICY admin_diagnostics ON diagnostic_runs FOR ALL USING (has_role('admin'));
CREATE POLICY admin_automation ON automation_jobs FOR ALL USING (has_role('admin'));
CREATE POLICY admin_cloud ON cloud_providers FOR ALL USING (has_role('admin'));

-- Network engineers can write topology, IPAM, diagnostics
CREATE POLICY neteng_topology_write ON network_nodes FOR INSERT, UPDATE, DELETE USING (has_role('network_engineer'));
CREATE POLICY neteng_ipam_write ON ip_networks FOR INSERT, UPDATE, DELETE USING (has_role('network_engineer'));
CREATE POLICY neteng_subnet_write ON subnets FOR INSERT, UPDATE, DELETE USING (has_role('network_engineer'));
CREATE POLICY neteng_ip_write ON ip_addresses FOR INSERT, UPDATE, DELETE USING (has_role('network_engineer'));
CREATE POLICY neteng_diag_write ON diagnostic_runs FOR INSERT, UPDATE USING (has_role('network_engineer'));

-- Security analysts can write security alerts
CREATE POLICY sec_alert_write ON security_alerts FOR INSERT, UPDATE USING (has_role('security_analyst'));

-- Function to get current user ID (set by middleware)
CREATE OR REPLACE FUNCTION current_user_id()
RETURNS UUID LANGUAGE sql STABLE AS $$
    SELECT NULLIF(current_setting('app.current_user_id', true), '')::uuid
$$;

-- Function to check user role
CREATE OR REPLACE FUNCTION has_role(p_role_name TEXT)
RETURNS BOOLEAN LANGUAGE sql STABLE AS $$
    SELECT EXISTS (
        SELECT 1 FROM user_roles ur
        JOIN roles r ON r.id = ur.role_id
        WHERE ur.user_id = current_user_id() AND r.name = p_role_name
    )
$$;

-- ============================================================================
-- VIEWS FOR COMMON QUERIES
-- ============================================================================

-- Topology view with node and connection counts
CREATE VIEW topology_summary AS
SELECT
    COUNT(DISTINCT n.id) AS total_nodes,
    COUNT(DISTINCT CASE WHEN n.status = 'online' THEN n.id END) AS online_nodes,
    COUNT(DISTINCT CASE WHEN n.status = 'offline' THEN n.id END) AS offline_nodes,
    COUNT(DISTINCT CASE WHEN n.status = 'degraded' THEN n.id END) AS degraded_nodes,
    COUNT(DISTINCT c.id) AS total_connections,
    COUNT(DISTINCT CASE WHEN c.status = 'up' THEN c.id END) AS up_connections,
    COUNT(DISTINCT CASE WHEN c.status = 'down' THEN c.id END) AS down_connections
FROM network_nodes n
LEFT JOIN network_connections c ON c.source_node_id = n.id OR c.target_node_id = n.id;

-- IPAM summary view
CREATE VIEW ipam_summary AS
SELECT
    COUNT(DISTINCT n.id) AS total_networks,
    COUNT(DISTINCT s.id) AS total_subnets,
    SUM(CASE WHEN ip.status = 'allocated' THEN 1 ELSE 0 END) AS allocated_ips,
    SUM(CASE WHEN ip.status = 'reserved' THEN 1 ELSE 0 END) AS reserved_ips,
    SUM(CASE WHEN ip.status = 'available' THEN 1 ELSE 0 END) AS available_ips,
    SUM(CASE WHEN ip.status = 'conflict' THEN 1 ELSE 0 END) AS conflict_ips
FROM ip_networks n
LEFT JOIN subnets s ON s.network_id = n.id
LEFT JOIN ip_addresses ip ON ip.subnet_id = s.id;

-- Active alerts summary
CREATE VIEW active_alerts_summary AS
SELECT
    severity,
    COUNT(*) AS count
FROM alerts
WHERE status = 'firing'
GROUP BY severity;

-- Security alerts summary
CREATE VIEW security_alerts_summary AS
SELECT
    severity,
    status,
    COUNT(*) AS count
FROM security_alerts
GROUP BY severity, status;

-- ============================================================================
-- GRANTS
-- ============================================================================

-- Application role (used by backend service)
CREATE ROLE netsphere_app WITH LOGIN;
GRANT CONNECT ON DATABASE netsphere TO netsphere_app;
GRANT USAGE ON SCHEMA public TO netsphere_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO netsphere_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO netsphere_app;
GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA public TO netsphere_app;

-- Read-only role for reporting
CREATE ROLE netsphere_readonly WITH LOGIN;
GRANT CONNECT ON DATABASE netsphere TO netsphere_readonly;
GRANT USAGE ON SCHEMA public TO netsphere_readonly;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO netsphere_readonly;
GRANT SELECT ON ALL SEQUENCES IN SCHEMA public TO netsphere_readonly;

-- Migration role
CREATE ROLE netsphere_migrate WITH LOGIN;
GRANT CONNECT ON DATABASE netsphere TO netsphere_migrate;
GRANT ALL ON SCHEMA public TO netsphere_migrate;
GRANT ALL ON ALL TABLES IN SCHEMA public TO netsphere_migrate;
GRANT ALL ON ALL SEQUENCES IN SCHEMA public TO netsphere_migrate;
GRANT ALL ON ALL FUNCTIONS IN SCHEMA public TO netsphere_migrate;

-- ============================================================================
-- COMMENTS
-- ============================================================================

COMMENT ON TABLE users IS 'Platform users with authentication and authorization';
COMMENT ON TABLE roles IS 'RBAC roles with JSON permissions';
COMMENT ON TABLE network_nodes IS 'Network devices and cloud resources in topology';
COMMENT ON TABLE network_connections IS 'Links between network nodes (graph edges)';
COMMENT ON TABLE ip_networks IS 'Top-level CIDR blocks (supernets)';
COMMENT ON TABLE subnets IS 'Hierarchical subnets within networks';
COMMENT ON TABLE ip_addresses IS 'Individual IP address allocations';
COMMENT ON TABLE metric_definitions IS 'Catalog of collectable metrics';
COMMENT ON TABLE device_metrics IS 'Time-series metric samples (metadata only, values in Prometheus)';
COMMENT ON TABLE alert_rules IS 'Threshold-based alerting rules';
COMMENT ON TABLE alerts IS 'Active and historical alert instances';
COMMENT ON TABLE security_events IS 'Normalized security events from log sources';
COMMENT ON TABLE detection_rules IS 'Sigma-inspired detection rules';
COMMENT ON TABLE security_alerts IS 'Correlated security incidents';
COMMENT ON TABLE diagnostic_checks IS 'Catalog of available diagnostic checks';
COMMENT ON TABLE diagnostic_runs IS 'Executed diagnostic sessions';
COMMENT ON TABLE diagnostic_results IS 'Individual check results within a run';
COMMENT ON TABLE diagnostic_reports IS 'Aggregated diagnostic findings with root cause';
COMMENT ON TABLE ai_conversations IS 'AI assistant conversation sessions';
COMMENT ON TABLE ai_messages IS 'Messages within AI conversations';
COMMENT ON TABLE ai_tools IS 'Tool definitions for LLM function calling';
COMMENT ON TABLE automation_jobs IS 'Scheduled or on-demand automation definitions';
COMMENT ON TABLE automation_runs IS 'Executions of automation jobs';
COMMENT ON TABLE approval_requests IS 'Human approval workflow for dangerous operations';
COMMENT ON TABLE audit_logs IS 'Immutable audit trail of all state changes';
COMMENT ON TABLE cloud_providers IS 'Configured cloud provider connections';
COMMENT ON TABLE cloud_resources IS 'Resources synchronized from cloud providers';

COMMENT ON FUNCTION calculate_cidr_details(CIDR) IS 'Returns network/broadcast/host details for a CIDR';
COMMENT ON FUNCTION check_ip_conflict(UUID, INET) IS 'Checks if an IP is already allocated in a subnet';
COMMENT ON FUNCTION get_next_available_ip(UUID) IS 'Finds the first unallocated IP in a subnet';
COMMENT ON FUNCTION current_user_id() IS 'Returns the current request user ID (set by middleware)';
COMMENT ON FUNCTION has_role(TEXT) IS 'Checks if current user has a specific role';