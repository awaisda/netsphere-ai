export type UUID = string;

export interface PaginatedResponse<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
  pages: number;
}

export interface ErrorResponse {
  detail: string;
  code: string;
  params?: Record<string, unknown>;
}

export interface ValidationErrorDetail {
  loc: string[];
  msg: string;
  type: string;
}

export interface ValidationErrorResponse {
  detail: ValidationErrorDetail[];
}

export interface TokenResponse {
  access_token: string;
  refresh_token: string;
  token_type: 'bearer';
  expires_in: number;
}

export interface RefreshTokenRequest {
  refresh_token: string;
}

export interface RefreshTokenResponse {
  access_token: string;
  token_type: 'bearer';
  expires_in: number;
  refresh_token?: string | null;
}

export interface UserResponse {
  id: UUID;
  email: string;
  username: string;
  full_name: string | null;
  is_active: boolean;
  is_superuser: boolean;
  tenant_id?: string | null;
  mfa_enabled: boolean;
  last_login: string | null;
  created_at: string;
}

export interface UserCreate {
  email: string;
  username: string;
  password: string;
  full_name?: string;
}

export interface UserUpdate {
  email?: string;
  full_name?: string;
  is_active?: boolean;
}

export interface MFAEnableResponse {
  secret: string;
  qr_code: string;
  qr_code_image?: string | null;
  backup_codes: string[];
}

export interface MFAVerifyRequest {
  code: string;
}

export interface APIKeyCreate {
  name: string;
  scopes: string[];
  expires_at?: string;
}

export interface APIKeyResponse {
  id: UUID;
  name: string;
  key_prefix: string;
  scopes: string[];
  expires_at: string | null;
  created_at: string;
}

export interface APIKeyCreateResponse extends APIKeyResponse {
  key: string;
}

export interface RoleResponse {
  id: UUID;
  name: string;
  description: string | null;
  permissions: Record<string, string[]>;
  created_at: string;
}

export type NodeType = 
  | 'router' 
  | 'switch' 
  | 'server' 
  | 'vm' 
  | 'container' 
  | 'vpc' 
  | 'subnet' 
  | 'gateway' 
  | 'firewall' 
  | 'cloud_resource';

export type ConnectionType = 
  | 'ethernet' 
  | 'fiber' 
  | 'wireless' 
  | 'vpn' 
  | 'tunnel' 
  | 'logical';

export type NodeStatus = 
  | 'online' 
  | 'offline' 
  | 'degraded' 
  | 'maintenance' 
  | 'unknown';

export type ConnectionStatus = 
  | 'up' 
  | 'down' 
  | 'degraded';

export interface NodeCreate {
  name: string;
  node_type: NodeType;
  vendor?: string;
  model?: string;
  os_version?: string;
  management_ip?: string;
  location?: string;
  rack?: string;
  metadata?: Record<string, unknown>;
  labels?: string[];
}

export interface NodeUpdate {
  name?: string;
  vendor?: string;
  model?: string;
  os_version?: string;
  management_ip?: string;
  location?: string;
  rack?: string;
  metadata?: Record<string, unknown>;
  labels?: string[];
  status?: NodeStatus;
}

export interface NodeResponse {
  id: UUID;
  name: string;
  node_type: NodeType;
  vendor: string | null;
  model: string | null;
  os_version: string | null;
  management_ip: string | null;
  location: string | null;
  rack: string | null;
  status: NodeStatus;
  metadata: Record<string, unknown>;
  labels: string[];
  created_by: UUID | null;
  created_at: string;
  updated_at: string;
}

export interface NodeDetailResponse extends NodeResponse {
  connections: ConnectionResponse[];
}

export interface ConnectionCreate {
  source_node_id: UUID;
  target_node_id: UUID;
  source_interface?: string;
  target_interface?: string;
  connection_type: ConnectionType;
  bandwidth_mbps?: number;
  latency_ms?: number;
  metadata?: Record<string, unknown>;
}

export interface ConnectionResponse {
  id: UUID;
  source_node_id: UUID;
  target_node_id: UUID;
  source_interface: string | null;
  target_interface: string | null;
  connection_type: ConnectionType;
  bandwidth_mbps: number | null;
  latency_ms: number | null;
  status: ConnectionStatus;
  metadata: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface TopologyGraph {
  nodes: NodeResponse[];
  edges: ConnectionResponse[];
}

export interface PathResponse {
  path: UUID[];
  total_latency_ms: number;
  total_bandwidth_mbps: number;
  hops: number;
}

export interface NodeStatusResponse {
  node_id: UUID;
  status: NodeStatus;
  last_check: string;
  response_time_ms: number | null;
  uptime_percentage: number | null;
}

export interface TopologyFilters {
  node_types?: NodeType[];
  status?: NodeStatus[];
  include_connections?: boolean;
  depth?: number;
}

export interface NetworkCreate {
  name: string;
  cidr: string;
  description?: string;
  vlan_id?: number;
  vrf_name?: string;
}

export interface NetworkResponse {
  id: UUID;
  name: string;
  cidr: string;
  version: number;
  description: string | null;
  vlan_id: number | null;
  vrf_name: string | null;
  created_by: UUID | null;
  created_at: string;
  updated_at: string;
}

export interface NetworkDetailResponse extends NetworkResponse {
  subnets: SubnetResponse[];
}

export interface SubnetCreate {
  network_id: UUID;
  parent_subnet_id?: UUID;
  name: string;
  cidr: string;
  gateway_ip?: string;
  vlan_id?: number;
  vrf_name?: string;
  purpose?: string;
  description?: string;
}

export interface SubnetResponse {
  id: UUID;
  network_id: UUID;
  parent_subnet_id: UUID | null;
  name: string;
  cidr: string;
  version: number;
  gateway_ip: string | null;
  broadcast_ip: string | null;
  vlan_id: number | null;
  vrf_name: string | null;
  purpose: string | null;
  is_reserved: boolean;
  created_by: UUID | null;
  created_at: string;
  updated_at: string;
}

export interface SubnetUtilizationResponse {
  subnet_id: UUID;
  name: string;
  cidr: string;
  total_hosts: number;
  allocated_count: number;
  reserved_count: number;
  available_count: number;
  utilization_pct: number;
}

export interface IPAllocateRequest {
  ip_address?: string;
  allocation_type?: 'static' | 'dhcp' | 'reserved';
  hostname?: string;
  mac_address?: string;
  node_id?: UUID;
  description?: string;
}

export interface IPAddressResponse {
  id: UUID;
  subnet_id: UUID;
  ip_address: string;
  version: number;
  status: 'available' | 'allocated' | 'reserved' | 'conflict';
  allocation_type: string | null;
  hostname: string | null;
  mac_address: string | null;
  node_id: UUID | null;
  description: string | null;
  allocated_by: UUID | null;
  allocated_at: string | null;
  expires_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface IPAddressUpdate {
  status?: 'available' | 'allocated' | 'reserved' | 'conflict';
  hostname?: string;
  description?: string;
}

export interface CIDRCalculationRequest {
  cidr: string;
  subnet_count?: number;
  hosts_per_subnet?: number;
}

export interface CIDRCalculationResponse {
  network_address: string;
  broadcast_address: string;
  first_host: string;
  last_host: string;
  total_hosts: number;
  usable_hosts: number;
  subnet_mask: string;
  wildcard_mask: string;
  subnets: Array<{
    cidr: string;
    network_address: string;
    broadcast_address: string;
    usable_hosts: number;
  }>;
}

export interface MetricQueryRequest {
  node_ids?: UUID[];
  metric_names?: string[];
  start: string;
  end: string;
  step?: string;
}

export interface MetricQueryResponse {
  results: Array<{
    metric_name: string;
    labels: Record<string, string>;
    values: number[][];
  }>;
}

export interface NodeHealthResponse {
  node_id: UUID;
  health_score: number;
  status: string;
  metrics: Record<string, unknown>;
  issues: Array<Record<string, unknown>>;
}

export interface AlertRuleCreate {
  name: string;
  description?: string;
  metric_name: string;
  condition: 'gt' | 'lt' | 'gte' | 'lte' | 'eq' | 'neq';
  threshold: number;
  duration_seconds?: number;
  severity: 'info' | 'warning' | 'critical';
  labels?: Record<string, unknown>;
  annotations?: Record<string, unknown>;
}

export interface AlertRuleResponse {
  id: UUID;
  name: string;
  metric_name: string;
  condition: string;
  threshold: number;
  duration_seconds: number;
  severity: string;
  is_enabled: boolean;
  created_by: UUID | null;
  created_at: string;
  updated_at: string;
}

export interface AlertResponse {
  id: UUID;
  rule_id: UUID | null;
  node_id: UUID | null;
  metric_name: string | null;
  current_value: number | null;
  threshold: number | null;
  severity: 'info' | 'warning' | 'critical';
  status: 'firing' | 'acknowledged' | 'resolved';
  labels: Record<string, unknown>;
  annotations: Record<string, unknown>;
  starts_at: string;
  acknowledged_at: string | null;
  acknowledged_by: UUID | null;
  resolved_at: string | null;
}

export interface MetricDefinitionResponse {
  id: UUID;
  name: string;
  display_name: string | null;
  unit: string | null;
  metric_type: string;
  description: string | null;
  retention_days: number;
}

export interface SecurityEventResponse {
  id: number;
  event_type: string;
  source_ip: string | null;
  destination_ip: string | null;
  source_port: number | null;
  destination_port: number | null;
  protocol: string | null;
  severity: 'low' | 'medium' | 'high' | 'critical';
  confidence: number;
  detection_method: string | null;
  rule_id: UUID | null;
  node_id: UUID | null;
  detected_at: string;
}

export interface SecurityAlertResponse {
  id: UUID;
  title: string;
  description: string | null;
  severity: 'low' | 'medium' | 'high' | 'critical';
  status: 'open' | 'investigating' | 'acknowledged' | 'resolved' | 'false_positive';
  source_events: number[];
  affected_nodes: UUID[];
  mitre_tactics: string[];
  mitre_techniques: string[];
  assigned_to: UUID | null;
  created_at: string;
  updated_at: string;
  resolved_at: string | null;
}

export interface SecurityAlertUpdate {
  status?: 'open' | 'investigating' | 'acknowledged' | 'resolved' | 'false_positive';
  assigned_to?: UUID;
}

export interface DetectionRuleCreate {
  name: string;
  description?: string;
  rule_type: 'threshold' | 'pattern' | 'behavioral' | 'ml';
  query: string;
  severity: 'low' | 'medium' | 'high' | 'critical';
  mitre_technique?: string;
}

export interface DetectionRuleResponse {
  id: UUID;
  name: string;
  rule_type: string;
  severity: string;
  is_enabled: boolean;
  created_by: UUID | null;
  created_at: string;
}

export interface DiagnosticCheckResponse {
  id: UUID;
  name: string;
  display_name: string | null;
  category: string | null;
  description: string | null;
  check_type: string;
  parameters: Record<string, unknown>;
  timeout_seconds: number;
  is_enabled: boolean;
}

export interface DiagnosticRunCreate {
  name?: string;
  description?: string;
  source_node_id?: UUID;
  target_node_id?: UUID;
  target_ip?: string;
  target_port?: number;
  check_ids?: UUID[];
}

export interface DiagnosticRunResponse {
  id: UUID;
  name: string | null;
  status: 'pending' | 'running' | 'completed' | 'failed';
  created_at: string;
  started_at?: string | null;
  completed_at: string | null;
  target_ip?: string | null;
  target_port?: number | null;
  target_node_id?: UUID | null;
}

export interface DiagnosticRunDetailResponse extends DiagnosticRunResponse {
  description: string | null;
  source_node_id: UUID | null;
  target_node_id: UUID | null;
  target_ip: string | null;
  target_port: number | null;
  results: DiagnosticResultResponse[];
  started_at: string | null;
  completed_at: string | null;
}

export interface DiagnosticResultResponse {
  id: UUID;
  check_id: UUID;
  status: 'pass' | 'fail' | 'warning' | 'skipped' | null;
  output: string | null;
  evidence: Record<string, unknown>;
  duration_ms: number | null;
}

export interface DiagnosticReportResponse {
  id: UUID;
  run_id: UUID;
  problem_summary: string;
  root_cause: string | null;
  evidence: Record<string, unknown>;
  affected_nodes: UUID[];
  severity: 'low' | 'medium' | 'high' | 'critical' | null;
  recommended_solution: string | null;
  confidence_score: number | null;
  generated_by: 'auto' | 'ai_assistant' | 'manual' | null;
  created_at: string;
}

export interface ConnectivityTestRequest {
  source: UUID;
  target: UUID;
  port?: number;
  protocol?: 'tcp' | 'udp' | 'icmp';
}

export interface ConnectivityTestResponse {
  success: boolean;
  latency_ms: number | null;
  path: UUID[];
  hops: number;
  error: string | null;
}

export interface AIPendingAction {
  id: UUID;
  conversation_id: UUID | null;
  requested_by: UUID | null;
  source: 'chat' | 'mcp' | string;
  tool_name: string;
  arguments: Record<string, unknown>;
  summary: string;
  status: 'pending' | 'approved' | 'rejected' | 'failed' | 'expired';
  result: Record<string, unknown> | null;
  error: string | null;
  resolved_by: UUID | null;
  created_at: string;
  expires_at: string | null;
  resolved_at: string | null;
}

export interface ConversationCreate {
  title?: string;
  model?: string;
}

export interface ConversationResponse {
  id: UUID;
  title: string | null;
  model: string | null;
  created_at: string;
  updated_at: string;
}

export interface ConversationDetailResponse extends ConversationResponse {
  messages: MessageResponse[];
}

export interface MessageCreate {
  content: string;
}

export interface MessageResponse {
  id: UUID;
  role: 'user' | 'assistant' | 'tool';
  content: string | null;
  tool_calls: Record<string, unknown>[];
  tool_results: Record<string, unknown>[];
  tokens_used: number | null;
  model: string | null;
  created_at: string;
}

export interface AIToolResponse {
  id: UUID;
  name: string;
  description: string;
  parameters_schema: Record<string, unknown>;
  return_schema: Record<string, unknown> | null;
  is_destructive: boolean;
  requires_approval: boolean;
  category: string;
  is_enabled: boolean;
}

export interface AutomationJobCreate {
  name: string;
  description?: string;
  job_type: 'diagnostic' | 'validation' | 'alert_generation' | 'connectivity_test' | 'report_generation';
  schedule_cron?: string;
  parameters?: Record<string, unknown>;
  target_nodes?: UUID[];
  requires_approval?: boolean;
  dry_run_by_default?: boolean;
}

export interface AutomationJobResponse {
  id: UUID;
  name: string;
  job_type: string;
  schedule_cron: string | null;
  is_enabled: boolean;
  requires_approval: boolean;
  dry_run_by_default: boolean;
  created_by: UUID | null;
  created_at: string;
  updated_at: string;
}

export interface AutomationRunCreate {
  parameters?: Record<string, unknown>;
  dry_run?: boolean;
}

export interface AutomationRunResponse {
  id: UUID;
  job_id: UUID;
  status: 'pending' | 'waiting_approval' | 'running' | 'completed' | 'failed' | 'cancelled';
  trigger_type: 'manual' | 'scheduled' | 'event_driven';
  dry_run: boolean;
  approval_requested_at: string | null;
  approved_at: string | null;
  approved_by: UUID | null;
  started_at: string | null;
  completed_at: string | null;
  result_summary: string | null;
  error_message: string | null;
  parameters?: Record<string, unknown>;
  created_at: string;
}

export interface AutomationRunDetailResponse extends AutomationRunResponse {
  job: AutomationJobResponse;
}

export interface ApprovalRequestResponse {
  id: UUID;
  run_id: UUID;
  requested_by: UUID | null;
  approvers: UUID[];
  approval_type: 'any' | 'all' | 'majority';
  status: 'pending' | 'approved' | 'rejected' | 'expired';
  expires_at: string | null;
  created_at: string;
}

export interface SimulationTopologyCreate {
  name: string;
  description?: string;
  topology_definition: Record<string, unknown>;
  engine?: 'docker' | 'mininet';
}

export interface SimulationTopologyResponse {
  id: UUID;
  name: string;
  description: string | null;
  engine: string;
  status: 'defined' | 'deploying' | 'running' | 'stopped' | 'error';
  topology_definition: Record<string, unknown>;
  deploy_details?: Record<string, unknown>;
  error_message?: string | null;
  deployed_at?: string | null;
  created_at: string;
  updated_at?: string | null;
}

export interface ImpairmentCreate {
  type: 'latency' | 'packet_loss' | 'bandwidth_limit' | 'partition';
  target: Record<string, unknown>;
  parameters: Record<string, unknown>;
}

export interface ImpairmentResponse {
  id: UUID;
  topology_id?: UUID;
  type: string;
  target: Record<string, unknown>;
  parameters: Record<string, unknown>;
  active: boolean;
  created_at?: string;
  removed_at?: string | null;
}

export interface CloudProviderCreate {
  name: string;
  provider_type: 'aws' | 'azure' | 'gcp' | 'simulated';
  region?: string;
  credentials_ref?: string;
  is_simulated?: boolean;
  config?: Record<string, unknown>;
}

export interface CloudProviderResponse {
  id: UUID;
  name: string;
  provider_type: string;
  region: string | null;
  is_simulated: boolean;
  is_active: boolean;
  created_by: UUID | null;
  created_at: string;
  updated_at: string;
}

export interface CloudResourceResponse {
  id: UUID;
  provider_id: UUID;
  resource_type: string;
  resource_id: string;
  name: string | null;
  region: string | null;
  properties: Record<string, unknown>;
  tags: Record<string, unknown>;
  node_id: UUID | null;
  last_synced_at: string;
}

export interface AuditLogResponse {
  id: number;
  user_id: UUID | null;
  action: string;
  resource_type: string | null;
  resource_id: UUID | null;
  old_values: Record<string, unknown> | null;
  new_values: Record<string, unknown> | null;
  ip_address: string | null;
  status: string | null;
  created_at: string;
}

export interface HealthResponse {
  status: 'healthy' | 'degraded' | 'unhealthy';
  version: string;
  timestamp: string;
}

export interface ReadinessResponse {
  ready: boolean;
  checks: Record<string, 'healthy' | 'unhealthy'>;
}