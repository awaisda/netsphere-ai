import axios, { type AxiosError, type AxiosInstance, type AxiosRequestConfig, type InternalAxiosRequestConfig } from 'axios';
import type {
  TokenResponse,
  RefreshTokenResponse,
  UserResponse,
  UserCreate,
  UserUpdate,
  MFAEnableResponse,
  APIKeyCreate,
  APIKeyResponse,
  APIKeyCreateResponse,
  RoleResponse,
  NodeCreate,
  NodeUpdate,
  NodeResponse,
  NodeDetailResponse,
  ConnectionCreate,
  ConnectionResponse,
  TopologyGraph,
  PathResponse,
  TopologyFilters,
  NetworkCreate,
  NetworkResponse,
  NetworkDetailResponse,
  SubnetCreate,
  SubnetResponse,
  SubnetUtilizationResponse,
  IPAllocateRequest,
  IPAddressResponse,
  IPAddressUpdate,
  CIDRCalculationRequest,
  CIDRCalculationResponse,
  MetricQueryRequest,
  MetricQueryResponse,
  NodeHealthResponse,
  AlertRuleCreate,
  AlertRuleResponse,
  AlertResponse,
  MetricDefinitionResponse,
  SecurityEventResponse,
  SecurityAlertResponse,
  SecurityAlertUpdate,
  DetectionRuleCreate,
  DetectionRuleResponse,
  DiagnosticCheckResponse,
  DiagnosticRunCreate,
  DiagnosticRunResponse,
  DiagnosticRunDetailResponse,
DiagnosticReportResponse,
  ConnectivityTestRequest,
  ConnectivityTestResponse,
  ConversationCreate,
  ConversationResponse,
  ConversationDetailResponse,
  MessageResponse,
  AIToolResponse,
  AIPendingAction,
  AutomationJobCreate,
  AutomationJobResponse,
  AutomationRunCreate,
  AutomationRunResponse,
  AutomationRunDetailResponse,
  SimulationTopologyCreate,
  SimulationTopologyResponse,
  ImpairmentCreate,
  ImpairmentResponse,
  CloudProviderCreate,
  CloudProviderResponse,
  CloudResourceResponse,
  AuditLogResponse,
  PaginatedResponse,
  UUID,
} from '../types/api';

const API_BASE_URL = import.meta.env.VITE_API_URL || '/api/v1';

/** Normalise list endpoints that return `{<key>: [...]}` or a bare array into the
 * `PaginatedResponse` shape the pages consume (`.items`). */
function toPage<T>(items: T[], params?: { page?: number; page_size?: number }, total?: number): PaginatedResponse<T> {
  const page = params?.page ?? 1;
  const pageSize = params?.page_size ?? (items.length || 20);
  const count = total ?? items.length;
  return { items, total: count, page, page_size: pageSize, pages: Math.max(1, Math.ceil(count / pageSize)) };
}

export interface PermissionsResponse {
  roles: string[];
  permissions: Record<string, string[]>;
  is_superuser: boolean;
}

export interface MFALoginRequired {
  mfa_required: true;
  mfa_token: string;
}

class ApiClient {
  private client: AxiosInstance;
  private refreshTokenPromise: Promise<string> | null = null;

  constructor() {
    this.client = axios.create({
      baseURL: API_BASE_URL,
      headers: {
        'Content-Type': 'application/json',
      },
      withCredentials: false,
      // FastAPI expects repeated query params (`?status=up&status=down`),
      // while axios would otherwise encode arrays as `status[]=up`.
      paramsSerializer: {
        serialize: (params: Record<string, unknown>) => {
          const search = new URLSearchParams();
          Object.entries(params).forEach(([key, value]) => {
            if (value === undefined || value === null || value === '') return;
            if (Array.isArray(value)) {
              value.forEach((item) => search.append(key, String(item)));
            } else {
              search.append(key, String(value));
            }
          });
          return search.toString();
        },
      },
    });

    this.client.interceptors.request.use(
      (config: InternalAxiosRequestConfig) => {
        const accessToken = localStorage.getItem('access_token');
        if (accessToken) {
          config.headers.Authorization = `Bearer ${accessToken}`;
        }
        return config;
      },
      (error) => Promise.reject(error)
    );

    this.client.interceptors.response.use(
      (response) => response,
      async (error: AxiosError) => {
        const originalRequest = error.config as AxiosRequestConfig & { _retry?: boolean };

        if (error.response?.status === 401 && !originalRequest._retry) {
          originalRequest._retry = true;

          try {
            const newAccessToken = await this.refreshAccessToken();
            if (originalRequest.headers) {
              originalRequest.headers.Authorization = `Bearer ${newAccessToken}`;
            }
            return this.client(originalRequest);
          } catch (refreshError) {
            this.clearAuth();
            window.location.href = '/login';
            return Promise.reject(refreshError);
          }
        }

        return Promise.reject(error);
      }
    );
  }

  private async refreshAccessToken(): Promise<string> {
    if (this.refreshTokenPromise) {
      return this.refreshTokenPromise;
    }

    const refreshToken = localStorage.getItem('refresh_token');
    if (!refreshToken) {
      throw new Error('No refresh token available');
    }

    this.refreshTokenPromise = (async () => {
      try {
        const response = await axios.post<RefreshTokenResponse>(
          `${API_BASE_URL}/auth/refresh`,
          { refresh_token: refreshToken },
          { headers: { 'Content-Type': 'application/json' } }
        );
        const { access_token, refresh_token } = response.data;
        localStorage.setItem('access_token', access_token);
        if (refresh_token) localStorage.setItem('refresh_token', refresh_token); // rotated: the old one is now dead
        return access_token;
      } finally {
        this.refreshTokenPromise = null;
      }
    })();

    return this.refreshTokenPromise;
  }

  /**
   * Approvals need a session that passed MFA in the last 15 minutes. When the
   * server answers MFA_STEP_UP_REQUIRED, ask for a code, upgrade the session via
   * /auth/mfa/step-up and retry once.
   */
  private async withMfaStepUp<T>(request: () => Promise<T>): Promise<T> {
    try {
      return await request();
    } catch (error) {
      const code = (error as AxiosError<{ code?: string }>).response?.data?.code;
      if (code !== 'MFA_STEP_UP_REQUIRED') throw error;
      const otp = window.prompt('Enter your 6-digit MFA code to confirm this approval');
      if (!otp) throw error;
      const response = await this.client.post<RefreshTokenResponse>('/auth/mfa/step-up', { code: otp.trim() });
      localStorage.setItem('access_token', response.data.access_token);
      return request();
    }
  }

  private clearAuth(): void {
    localStorage.removeItem('access_token');
    localStorage.removeItem('refresh_token');
    localStorage.removeItem('user');
  }

  getAuthHeaders(): Record<string, string> {
    const accessToken = localStorage.getItem('access_token');
    return accessToken ? { Authorization: `Bearer ${accessToken}` } : {};
  }

  // Auth endpoints
  async register(data: UserCreate): Promise<UserResponse> {
    const response = await this.client.post<UserResponse>('/auth/register', data);
    return response.data;
  }

  async login(username: string, password: string): Promise<TokenResponse | MFALoginRequired> {
    const formData = new URLSearchParams();
    formData.append('username', username);
    formData.append('password', password);
    const response = await this.client.post<TokenResponse & { mfa_required?: boolean; mfa_token?: string }>('/auth/login', formData, {
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    });
    const { mfa_required, mfa_token, ...tokens } = response.data;
    if (mfa_required && mfa_token) {
      return { mfa_required: true, mfa_token };
    }
    // Strip the MFA fields so callers can discriminate with `'mfa_required' in result`.
    return tokens;
  }

  async loginWithMFA(mfaToken: string, code: string): Promise<TokenResponse> {
    const response = await this.client.post<TokenResponse>('/auth/mfa/login', { mfa_token: mfaToken, code });
    return response.data;
  }

  async logout(refreshToken?: string | null): Promise<void> {
    await this.client.post('/auth/logout', refreshToken ? { refresh_token: refreshToken } : {});
  }

  async getMyPermissions(): Promise<PermissionsResponse> {
    const response = await this.client.get<PermissionsResponse>('/auth/me/permissions');
    return response.data;
  }

  async refreshToken(refreshToken: string): Promise<RefreshTokenResponse> {
    const response = await this.client.post<RefreshTokenResponse>('/auth/refresh', { refresh_token: refreshToken });
    return response.data;
  }

  async getMe(): Promise<UserResponse> {
    const response = await this.client.get<UserResponse>('/auth/me');
    return response.data;
  }

  async enableMFA(): Promise<MFAEnableResponse> {
    const response = await this.client.post<MFAEnableResponse>('/auth/mfa/enable');
    return response.data;
  }

  async verifyMFA(code: string): Promise<void> {
    await this.client.post('/auth/mfa/verify', { code });
  }

  async disableMFA(code: string): Promise<void> {
    await this.client.post('/auth/mfa/disable', { code });
  }

  async updateMe(data: { full_name?: string; email?: string }): Promise<UserResponse> {
    const response = await this.client.patch<UserResponse>('/users/me', data);
    return response.data;
  }

  async changePassword(currentPassword: string, newPassword: string): Promise<void> {
    await this.client.post('/users/me/change-password', { current_password: currentPassword, new_password: newPassword });
  }

  async getSessions(): Promise<Array<{ id: UUID; user_agent: string | null; ip_address: string | null; created_at: string; expires_at: string }>> {
    const response = await this.client.get('/auth/sessions');
    return response.data.sessions;
  }

  async revokeSession(sessionId: UUID): Promise<void> {
    await this.client.delete(`/auth/sessions/${sessionId}`);
  }

  async getApiKeys(): Promise<APIKeyResponse[]> {
    const response = await this.client.get<APIKeyResponse[]>('/users/me/api-keys');
    return response.data;
  }

  async createApiKey(data: APIKeyCreate): Promise<APIKeyCreateResponse> {
    const response = await this.client.post<APIKeyCreateResponse>('/users/me/api-keys', data);
    return response.data;
  }

  async revokeApiKey(keyId: UUID): Promise<void> {
    await this.client.delete(`/users/me/api-keys/${keyId}`);
  }

  // User management
  async getUsers(params?: { page?: number; page_size?: number; sort?: string }): Promise<PaginatedResponse<UserResponse>> {
    const response = await this.client.get<PaginatedResponse<UserResponse>>('/users', { params });
    return response.data;
  }

  async createUser(data: UserCreate): Promise<UserResponse> {
    const response = await this.client.post<UserResponse>('/users', data);
    return response.data;
  }

  async getUser(userId: UUID): Promise<UserResponse> {
    const response = await this.client.get<UserResponse>(`/users/${userId}`);
    return response.data;
  }

  async updateUser(userId: UUID, data: UserUpdate): Promise<UserResponse> {
    const response = await this.client.patch<UserResponse>(`/users/${userId}`, data);
    return response.data;
  }

  async deleteUser(userId: UUID): Promise<void> {
    await this.client.delete(`/users/${userId}`);
  }

  async assignRole(userId: UUID, roleId: UUID): Promise<void> {
    await this.client.post(`/users/${userId}/roles`, null, { params: { role_id: roleId } });
  }

  async removeRole(userId: UUID, roleId: UUID): Promise<void> {
    await this.client.delete(`/users/${userId}/roles/${roleId}`);
  }

  async getRoles(): Promise<RoleResponse[]> {
    const response = await this.client.get<RoleResponse[]>('/users/roles/');
    return response.data;
  }

  async createRole(name: string, description: string | undefined, permissions: Record<string, string[]>): Promise<RoleResponse> {
    const response = await this.client.post<RoleResponse>('/users/roles/', { name, description, permissions });
    return response.data;
  }

  async updateRole(roleId: UUID, data: Partial<{ name: string; description: string; permissions: Record<string, string[]> }>): Promise<RoleResponse> {
    const response = await this.client.patch<RoleResponse>(`/users/roles/${roleId}`, data);
    return response.data;
  }

  async deleteRole(roleId: UUID): Promise<void> {
    await this.client.delete(`/users/roles/${roleId}`);
  }

  // Topology
  async getTopology(filters?: TopologyFilters): Promise<TopologyGraph> {
    const response = await this.client.get<TopologyGraph>('/topology', { params: filters });
    return response.data;
  }

  async getTopologySummary(): Promise<{
    total_nodes: number;
    online_nodes: number;
    offline_nodes: number;
    degraded_nodes: number;
    total_connections: number;
    up_connections: number;
    down_connections: number;
  }> {
    const response = await this.client.get('/topology/summary');
    return response.data;
  }

  async createNode(data: NodeCreate): Promise<NodeResponse> {
    const response = await this.client.post<NodeResponse>('/topology', data);
    return response.data;
  }

  async getNode(nodeId: UUID): Promise<NodeDetailResponse> {
    const response = await this.client.get<NodeDetailResponse>(`/topology/nodes/${nodeId}`);
    return response.data;
  }

  async updateNode(nodeId: UUID, data: NodeUpdate): Promise<NodeResponse> {
    const response = await this.client.patch<NodeResponse>(`/topology/nodes/${nodeId}`, data);
    return response.data;
  }

  async getNodeSnmp(nodeId: UUID): Promise<{ configured: boolean; version: string | null }> {
    const response = await this.client.get(`/topology/nodes/${nodeId}/snmp`);
    return response.data;
  }

  async setNodeSnmp(
    nodeId: UUID,
    config: { version: '2c' | '3'; community?: string; username?: string; auth_key?: string; priv_key?: string }
  ): Promise<{ configured: boolean; version: string | null }> {
    const response = await this.client.put(`/topology/nodes/${nodeId}/snmp`, config);
    return response.data;
  }

  async pollNode(
    nodeId: UUID
  ): Promise<{ reachable: boolean; metrics_recorded: number; links_discovered: number; error: string | null }> {
    const response = await this.client.post(`/topology/nodes/${nodeId}/poll`);
    return response.data;
  }

  async setNodeSsh(nodeId: UUID, config: { username: string; password: string }): Promise<void> {
    await this.client.put(`/topology/nodes/${nodeId}/ssh`, config);
  }

  async backupNode(nodeId: UUID): Promise<{ changed: boolean; first?: boolean; snapshot_id: number }> {
    const response = await this.client.post(`/topology/nodes/${nodeId}/backup`);
    return response.data;
  }

  async getNodeConfigs(
    nodeId: UUID
  ): Promise<{ snapshots: Array<{ id: number; taken_at: string; sha256: string; size_bytes: number }> }> {
    const response = await this.client.get(`/topology/nodes/${nodeId}/configs`);
    return response.data;
  }

  async diffNodeConfigs(nodeId: UUID): Promise<{ identical: boolean; diff: string }> {
    const response = await this.client.get(`/topology/nodes/${nodeId}/configs/diff`);
    return response.data;
  }

  async getSyslog(params: { q?: string; max_severity?: number; node_id?: string }): Promise<{
    items: Array<{
      id: number;
      received_at: string;
      source_ip: string;
      severity: number;
      app_name: string | null;
      message: string;
    }>;
    total: number;
  }> {
    const response = await this.client.get('/monitoring/syslog', { params });
    return response.data;
  }

  async discoverDevices(
    cidr: string,
    community: string
  ): Promise<{
    scanned: number;
    responded: number;
    created: Array<{ ip: string; name: string; vendor: string | null; node_type: string }>;
    already_known: string[];
  }> {
    const response = await this.client.post('/topology/discover', { cidr, snmp: { version: '2c', community } });
    return response.data;
  }

  async getIncidents(): Promise<{
    incidents: Array<{
      id: string;
      severity: string;
      started_at: string;
      alert_count: number;
      node_count: number;
      nodes: Array<{ id: string; name: string }>;
      root_cause_candidate: { node_id: string; name: string; reason: string } | null;
    }>;
  }> {
    const response = await this.client.get('/monitoring/incidents');
    return response.data;
  }

  async getSsoEnabled(): Promise<boolean> {
    const response = await this.client.get<{ enabled: boolean }>('/auth/sso/config');
    return response.data.enabled;
  }

  async getChannels(): Promise<{
    channels: Array<{ id: string; name: string; kind: string; host: string; min_severity: string; is_enabled: boolean }>;
  }> {
    const response = await this.client.get('/monitoring/channels');
    return response.data;
  }

  async createChannel(data: { name: string; kind: 'slack' | 'webhook'; url: string; min_severity: string }): Promise<void> {
    await this.client.post('/monitoring/channels', data);
  }

  async testChannel(id: string): Promise<{ ok: boolean; error: string | null }> {
    const response = await this.client.post(`/monitoring/channels/${id}/test`);
    return response.data;
  }

  async deleteChannel(id: string): Promise<void> {
    await this.client.delete(`/monitoring/channels/${id}`);
  }

  async getMaintenance(): Promise<{
    windows: Array<{ id: string; name: string; node_id: string | null; starts_at: string; ends_at: string }>;
  }> {
    const response = await this.client.get('/monitoring/maintenance');
    return response.data;
  }

  async createMaintenance(data: { name: string; starts_at: string; ends_at: string; node_id?: string }): Promise<void> {
    await this.client.post('/monitoring/maintenance', data);
  }

  async deleteMaintenance(id: string): Promise<void> {
    await this.client.delete(`/monitoring/maintenance/${id}`);
  }

  async getReportHtml(days: number): Promise<string> {
    const response = await this.client.get<string>('/monitoring/report', {
      params: { days, format: 'html' },
      responseType: 'text',
    });
    return response.data;
  }

  async getOnboarding(): Promise<{
    steps: Array<{ id: string; title: string; done: boolean; hint: string; link: string }>;
    done: number;
    total: number;
  }> {
    const response = await this.client.get('/monitoring/onboarding');
    return response.data;
  }

  async getTenants(): Promise<{ tenants: Array<{ id: string; name: string }> }> {
    const response = await this.client.get('/users/tenants');
    return response.data;
  }

  async createTenant(name: string): Promise<{ id: string; name: string }> {
    const response = await this.client.post('/users/tenants', { name });
    return response.data;
  }

  async createCustomerUser(data: {
    email: string;
    username: string;
    password: string;
    full_name?: string;
    tenant_id: string;
  }): Promise<{ id: string }> {
    const response = await this.client.post('/users', data);
    return response.data;
  }

  async assignRoleByName(userId: string, roleName: string): Promise<void> {
    const roles = await this.client.get<Array<{ id: string; name: string }>>('/users/roles/');
    const role = roles.data.find((item) => item.name === roleName);
    if (!role) throw new Error(`Role ${roleName} not found`);
    await this.client.post(`/users/${userId}/roles`, null, { params: { role_id: role.id } });
  }

  async deleteNode(nodeId: UUID): Promise<void> {
    await this.client.delete(`/topology/nodes/${nodeId}`);
  }

  async getNodeStatus(nodeId: UUID): Promise<{
    node_id: UUID;
    status: string;
    last_check: string;
    response_time_ms: number | null;
    uptime_percentage: number | null;
  }> {
    const response = await this.client.get(`/topology/nodes/${nodeId}/status`);
    return response.data;
  }

  async createConnection(data: ConnectionCreate): Promise<ConnectionResponse> {
    const response = await this.client.post<ConnectionResponse>('/topology/connections', data);
    return response.data;
  }

  async deleteConnection(connectionId: UUID): Promise<void> {
    await this.client.delete(`/topology/connections/${connectionId}`);
  }

  async computePath(source: UUID, target: UUID, algorithm?: 'dijkstra' | 'bfs' | 'astar'): Promise<PathResponse> {
    const response = await this.client.get<PathResponse>('/topology/path', { params: { source, target, algorithm } });
    return response.data;
  }

  // IPAM
  async getNetworks(params?: { page?: number; page_size?: number; version?: number }): Promise<PaginatedResponse<NetworkResponse>> {
    const response = await this.client.get<PaginatedResponse<NetworkResponse>>('/ipam/networks', { params });
    return response.data;
  }

  async createNetwork(data: NetworkCreate): Promise<NetworkResponse> {
    const response = await this.client.post<NetworkResponse>('/ipam/networks', data);
    return response.data;
  }

  async getNetwork(networkId: UUID): Promise<NetworkDetailResponse> {
    const response = await this.client.get<NetworkDetailResponse>(`/ipam/networks/${networkId}`);
    return response.data;
  }

  async updateNetwork(networkId: UUID, data: Partial<NetworkCreate>): Promise<NetworkResponse> {
    const response = await this.client.patch<NetworkResponse>(`/ipam/networks/${networkId}`, data);
    return response.data;
  }

  async deleteNetwork(networkId: UUID): Promise<void> {
    await this.client.delete(`/ipam/networks/${networkId}`);
  }

  async getSubnets(params?: { network_id?: UUID; parent_subnet_id?: UUID }): Promise<{ subnets: SubnetResponse[] }> {
    const response = await this.client.get('/ipam/subnets', { params });
    return response.data;
  }

  async createSubnet(data: SubnetCreate): Promise<SubnetResponse> {
    const response = await this.client.post<SubnetResponse>('/ipam/subnets', data);
    return response.data;
  }

  async getSubnet(subnetId: UUID): Promise<SubnetResponse> {
    const response = await this.client.get<SubnetResponse>(`/ipam/subnets/${subnetId}`);
    return response.data;
  }

  async updateSubnet(subnetId: UUID, data: Partial<SubnetCreate>): Promise<SubnetResponse> {
    const response = await this.client.patch<SubnetResponse>(`/ipam/subnets/${subnetId}`, data);
    return response.data;
  }

  async deleteSubnet(subnetId: UUID): Promise<void> {
    await this.client.delete(`/ipam/subnets/${subnetId}`);
  }

  async getSubnetUtilization(subnetId: UUID): Promise<SubnetUtilizationResponse> {
    const response = await this.client.get<SubnetUtilizationResponse>(`/ipam/subnets/${subnetId}/utilization`);
    return response.data;
  }

  async getIPAddresses(subnetId: UUID, params?: { page?: number; page_size?: number; status?: string[] }): Promise<{ addresses: IPAddressResponse[] }> {
    const response = await this.client.get(`/ipam/subnets/${subnetId}/addresses`, { params });
    return response.data;
  }

  async allocateIP(subnetId: UUID, data: IPAllocateRequest): Promise<IPAddressResponse> {
    const response = await this.client.post<IPAddressResponse>(`/ipam/subnets/${subnetId}/addresses`, data);
    return response.data;
  }

  async getIPAddress(addressId: UUID): Promise<IPAddressResponse> {
    const response = await this.client.get<IPAddressResponse>(`/ipam/addresses/${addressId}`);
    return response.data;
  }

  async updateIPAddress(addressId: UUID, data: IPAddressUpdate): Promise<IPAddressResponse> {
    const response = await this.client.patch<IPAddressResponse>(`/ipam/addresses/${addressId}`, data);
    return response.data;
  }

  async releaseIP(addressId: UUID): Promise<void> {
    await this.client.delete(`/ipam/addresses/${addressId}`);
  }

  async calculateCIDR(data: CIDRCalculationRequest): Promise<CIDRCalculationResponse> {
    const response = await this.client.post<CIDRCalculationResponse>('/ipam/calculate', data);
    return response.data;
  }

  // Monitoring
  async queryMetrics(data: MetricQueryRequest): Promise<MetricQueryResponse> {
    const response = await this.client.post<MetricQueryResponse>('/monitoring/metrics', data);
    return response.data;
  }

  async getNodeHealth(nodeId: UUID): Promise<NodeHealthResponse> {
    const response = await this.client.get<NodeHealthResponse>(`/monitoring/nodes/${nodeId}/health`);
    return response.data;
  }

  async getAlerts(params?: { page?: number; page_size?: number; status?: string[]; severity?: string[]; node_id?: UUID }): Promise<PaginatedResponse<AlertResponse>> {
    const response = await this.client.get<PaginatedResponse<AlertResponse>>('/monitoring/alerts', { params });
    return response.data;
  }

  async acknowledgeAlert(alertId: UUID): Promise<void> {
    await this.client.post(`/monitoring/alerts/${alertId}/acknowledge`);
  }

  async getAlertRules(): Promise<AlertRuleResponse[]> {
    const response = await this.client.get<{ rules: AlertRuleResponse[] }>('/monitoring/rules');
    return response.data.rules;
  }

  async createAlertRule(data: AlertRuleCreate): Promise<AlertRuleResponse> {
    const response = await this.client.post<AlertRuleResponse>('/monitoring/rules', data);
    return response.data;
  }

  async updateAlertRule(ruleId: UUID, data: AlertRuleCreate): Promise<AlertRuleResponse> {
    const response = await this.client.patch<AlertRuleResponse>(`/monitoring/rules/${ruleId}`, data);
    return response.data;
  }

  async deleteAlertRule(ruleId: UUID): Promise<void> {
    await this.client.delete(`/monitoring/rules/${ruleId}`);
  }

  async getMetricDefinitions(): Promise<MetricDefinitionResponse[]> {
    const response = await this.client.get<{ definitions: MetricDefinitionResponse[] }>('/monitoring/definitions');
    return response.data.definitions;
  }

  // Security
  async getSecurityEvents(params?: { page?: number; page_size?: number; event_type?: string; severity?: string[]; source_ip?: string; start?: string; end?: string }): Promise<PaginatedResponse<SecurityEventResponse>> {
    const response = await this.client.get<PaginatedResponse<SecurityEventResponse>>('/security/events', { params });
    return response.data;
  }

  async getSecurityAlerts(params?: { page?: number; page_size?: number; status?: string[]; severity?: string[] }): Promise<PaginatedResponse<SecurityAlertResponse>> {
    const response = await this.client.get<PaginatedResponse<SecurityAlertResponse>>('/security/alerts', { params });
    return response.data;
  }

  async getSecurityAlert(alertId: UUID): Promise<SecurityAlertResponse> {
    const response = await this.client.get<SecurityAlertResponse>(`/security/alerts/${alertId}`);
    return response.data;
  }

  async updateSecurityAlert(alertId: UUID, data: SecurityAlertUpdate): Promise<SecurityAlertResponse> {
    const response = await this.client.patch<SecurityAlertResponse>(`/security/alerts/${alertId}`, data);
    return response.data;
  }

  async getDetectionRules(): Promise<DetectionRuleResponse[]> {
    const response = await this.client.get<{ rules: DetectionRuleResponse[] }>('/security/rules');
    return response.data.rules;
  }

  async createDetectionRule(data: DetectionRuleCreate): Promise<DetectionRuleResponse> {
    const response = await this.client.post<DetectionRuleResponse>('/security/rules', data);
    return response.data;
  }

  // Diagnostics
  async getDiagnosticChecks(): Promise<DiagnosticCheckResponse[]> {
    const response = await this.client.get<{ checks: DiagnosticCheckResponse[] }>('/diagnostics/checks');
    return response.data.checks;
  }

  async getDiagnosticRuns(params?: { page?: number; page_size?: number }): Promise<PaginatedResponse<DiagnosticRunResponse>> {
    const response = await this.client.get<DiagnosticRunResponse[]>('/diagnostics/runs', { params });
    return toPage(response.data, params);
  }

  async createDiagnosticRun(data: DiagnosticRunCreate): Promise<DiagnosticRunResponse> {
    const response = await this.client.post<DiagnosticRunResponse>('/diagnostics/runs', data);
    return response.data;
  }

  async getDiagnosticRun(runId: UUID): Promise<DiagnosticRunDetailResponse> {
    const response = await this.client.get<DiagnosticRunDetailResponse>(`/diagnostics/runs/${runId}`);
    return response.data;
  }

  async getDiagnosticReport(runId: UUID): Promise<DiagnosticReportResponse> {
    const response = await this.client.get<DiagnosticReportResponse>(`/diagnostics/runs/${runId}/report`);
    return response.data;
  }

  async testConnectivity(data: ConnectivityTestRequest): Promise<ConnectivityTestResponse> {
    const response = await this.client.post<ConnectivityTestResponse>('/diagnostics/connectivity', data);
    return response.data;
  }

  // AI Assistant
  async getConversations(params?: { page?: number; page_size?: number }): Promise<PaginatedResponse<ConversationResponse>> {
    const response = await this.client.get<{ conversations: ConversationResponse[] }>('/ai/conversations', { params });
    return toPage(response.data.conversations, params);
  }

  async createConversation(data: ConversationCreate): Promise<ConversationResponse> {
    const response = await this.client.post<ConversationResponse>('/ai/conversations', data);
    return response.data;
  }

  async getConversation(conversationId: UUID): Promise<ConversationDetailResponse> {
    const response = await this.client.get<ConversationDetailResponse>(`/ai/conversations/${conversationId}`);
    return response.data;
  }

  async deleteConversation(conversationId: UUID): Promise<void> {
    await this.client.delete(`/ai/conversations/${conversationId}`);
  }

  async sendMessage(conversationId: UUID, content: string): Promise<MessageResponse> {
    const response = await this.client.post<MessageResponse>(`/ai/conversations/${conversationId}/messages`, { content });
    return response.data;
  }

  async getAIActions(params?: { status?: string; conversation_id?: UUID }): Promise<AIPendingAction[]> {
    const response = await this.client.get<AIPendingAction[]>('/ai/actions', { params });
    return response.data;
  }

  async approveAIAction(actionId: UUID): Promise<AIPendingAction> {
    const response = await this.withMfaStepUp(() => this.client.post<AIPendingAction>(`/ai/actions/${actionId}/approve`));
    return response.data;
  }

  async rejectAIAction(actionId: UUID, reason?: string): Promise<AIPendingAction> {
    const response = await this.client.post<AIPendingAction>(`/ai/actions/${actionId}/reject`, { reason });
    return response.data;
  }

  async getAITools(): Promise<AIToolResponse[]> {
    const response = await this.client.get<{ tools: AIToolResponse[] }>('/ai/tools');
    return response.data.tools;
  }

  // Automation
  async getAutomationJobs(params?: { page?: number; page_size?: number }): Promise<PaginatedResponse<AutomationJobResponse>> {
    const response = await this.client.get<{ jobs: AutomationJobResponse[] }>('/automation/jobs', { params });
    return toPage(response.data.jobs, params);
  }

  async createAutomationJob(data: AutomationJobCreate): Promise<AutomationJobResponse> {
    const response = await this.client.post<AutomationJobResponse>('/automation/jobs', data);
    return response.data;
  }

  async getAutomationJob(jobId: UUID): Promise<AutomationJobResponse> {
    const response = await this.client.get<AutomationJobResponse>(`/automation/jobs/${jobId}`);
    return response.data;
  }

  async updateAutomationJob(jobId: UUID, data: AutomationJobCreate): Promise<AutomationJobResponse> {
    const response = await this.client.patch<AutomationJobResponse>(`/automation/jobs/${jobId}`, data);
    return response.data;
  }

  async deleteAutomationJob(jobId: UUID): Promise<void> {
    await this.client.delete(`/automation/jobs/${jobId}`);
  }

  async runAutomationJob(jobId: UUID, data: AutomationRunCreate): Promise<AutomationRunResponse> {
    const response = await this.client.post<AutomationRunResponse>(`/automation/jobs/${jobId}/run`, data);
    return response.data;
  }

  async getAutomationRuns(params?: { page?: number; page_size?: number }): Promise<PaginatedResponse<AutomationRunResponse>> {
    const response = await this.client.get<{ runs: AutomationRunResponse[] }>('/automation/runs', { params });
    return toPage(response.data.runs, params);
  }

  async getAutomationRun(runId: UUID): Promise<AutomationRunDetailResponse> {
    const response = await this.client.get<AutomationRunDetailResponse>(`/automation/runs/${runId}`);
    return response.data;
  }

  async approveAutomationRun(runId: UUID): Promise<void> {
    await this.withMfaStepUp(() => this.client.post(`/automation/runs/${runId}/approve`));
  }

  async rejectAutomationRun(runId: UUID, reason: string): Promise<void> {
    await this.client.post(`/automation/runs/${runId}/reject`, { reason });
  }

  // Simulation
  async getSimulationTopologies(params?: { page?: number; page_size?: number }): Promise<PaginatedResponse<SimulationTopologyResponse>> {
    const response = await this.client.get<{ topologies: SimulationTopologyResponse[]; total: number }>('/simulation/topologies', { params });
    return toPage(response.data.topologies, params, response.data.total);
  }

  async createSimulationTopology(data: SimulationTopologyCreate): Promise<SimulationTopologyResponse> {
    const response = await this.client.post<SimulationTopologyResponse>('/simulation/topologies', data);
    return response.data;
  }

  async getSimulationTopology(topologyId: UUID): Promise<SimulationTopologyResponse> {
    const response = await this.client.get<SimulationTopologyResponse>(`/simulation/topologies/${topologyId}`);
    return response.data;
  }

  async deploySimulation(topologyId: UUID): Promise<SimulationTopologyResponse> {
    const response = await this.client.post<SimulationTopologyResponse>(`/simulation/topologies/${topologyId}/deploy`);
    return response.data;
  }

  async destroySimulation(topologyId: UUID): Promise<SimulationTopologyResponse> {
    const response = await this.client.delete<SimulationTopologyResponse>(`/simulation/topologies/${topologyId}/destroy`);
    return response.data;
  }

  async deleteSimulationTopology(topologyId: UUID): Promise<void> {
    await this.client.delete(`/simulation/topologies/${topologyId}`);
  }

  async getImpairments(topologyId: UUID): Promise<ImpairmentResponse[]> {
    const response = await this.client.get<ImpairmentResponse[]>(`/simulation/topologies/${topologyId}/impairments`);
    return response.data;
  }

  async injectImpairment(topologyId: UUID, data: ImpairmentCreate): Promise<ImpairmentResponse> {
    const response = await this.client.post<ImpairmentResponse>(`/simulation/topologies/${topologyId}/impairments`, data);
    return response.data;
  }

  async removeImpairment(topologyId: UUID, impairmentId: UUID): Promise<void> {
    await this.client.delete(`/simulation/topologies/${topologyId}/impairments/${impairmentId}`);
  }

  // Cloud
  async getCloudProviders(): Promise<CloudProviderResponse[]> {
    const response = await this.client.get<{ providers: CloudProviderResponse[] }>('/cloud/providers');
    return response.data.providers;
  }

  async createCloudProvider(data: CloudProviderCreate): Promise<CloudProviderResponse> {
    const response = await this.client.post<CloudProviderResponse>('/cloud/providers', data);
    return response.data;
  }

  async getCloudProvider(providerId: UUID): Promise<CloudProviderResponse> {
    const response = await this.client.get<CloudProviderResponse>(`/cloud/providers/${providerId}`);
    return response.data;
  }

  async updateCloudProvider(providerId: UUID, data: CloudProviderCreate): Promise<CloudProviderResponse> {
    const response = await this.client.patch<CloudProviderResponse>(`/cloud/providers/${providerId}`, data);
    return response.data;
  }

  async deleteCloudProvider(providerId: UUID): Promise<void> {
    await this.client.delete(`/cloud/providers/${providerId}`);
  }

  async syncCloudProvider(providerId: UUID): Promise<{ total: number; created: number; updated: number; removed: number; synced_at: string }> {
    const response = await this.client.post(`/cloud/providers/${providerId}/sync`);
    return response.data;
  }

  async getCloudResources(providerId: UUID, params?: { page?: number; page_size?: number; resource_type?: string }): Promise<PaginatedResponse<CloudResourceResponse>> {
    const response = await this.client.get<{ resources: CloudResourceResponse[] }>(`/cloud/providers/${providerId}/resources`, { params });
    return toPage(response.data.resources, params);
  }

  // Audit
  async getAuditLogs(params?: { page?: number; page_size?: number; user_id?: UUID; action?: string; resource_type?: string; start?: string; end?: string }): Promise<PaginatedResponse<AuditLogResponse>> {
    const response = await this.client.get<{ logs: AuditLogResponse[] }>('/audit/logs', { params });
    return toPage(response.data.logs, params);
  }

  // Health
  async getHealth(): Promise<{ status: string; version: string; timestamp: string }> {
    const response = await axios.get('/health');
    return response.data;
  }

  async getReadiness(): Promise<{ ready: boolean; checks: Record<string, 'healthy' | 'unhealthy'> }> {
    const response = await axios.get('/health/ready');
    return response.data;
  }
}

export const api = new ApiClient();
export default api;