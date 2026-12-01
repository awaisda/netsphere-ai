from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any, Literal, Generic, TypeVar
from uuid import UUID
from enum import Enum
from pydantic import BaseModel, Field, EmailStr, field_validator, model_validator, ConfigDict
from ipaddress import IPv4Network, IPv4Address, IPv6Network, IPv6Address
import ipaddress


# ============================================================================
# COMMON SCHEMAS
# ============================================================================

_NETWORK_TYPES = (
    ipaddress.IPv4Address, ipaddress.IPv6Address,
    ipaddress.IPv4Network, ipaddress.IPv6Network,
    ipaddress.IPv4Interface, ipaddress.IPv6Interface,
)


def _stringify_network_values(value: Any) -> Any:
    if isinstance(value, _NETWORK_TYPES):
        return str(value)
    if isinstance(value, list):
        return [str(item) if isinstance(item, _NETWORK_TYPES) else item for item in value]
    return value


class BaseSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    @field_validator("*", mode="before")
    @classmethod
    def _coerce_network_types(cls, value: Any) -> Any:
        # asyncpg returns INET/CIDR columns as ipaddress objects; the API exposes strings.
        return _stringify_network_values(value)


# SQLAlchemy reserves `metadata` on declarative models, so the ORM attribute is
# `metadata_`. Requests accept "metadata" and dump as `metadata_` for the ORM;
# responses read `metadata_` and serialise as "metadata".
def MetadataIn(default_factory=dict):
    return Field(default_factory=default_factory, alias="metadata")


def MetadataOut():
    return Field(default_factory=dict, validation_alias="metadata_", serialization_alias="metadata")


T = TypeVar("T")


class PaginatedResponse(BaseSchema, Generic[T]):
    # Parametrise in response_model (e.g. PaginatedResponse[UserResponse]) so ORM
    # rows are converted through the item schema instead of failing to serialize.
    items: List[T]
    total: int
    page: int
    page_size: int
    pages: int


class ErrorResponse(BaseSchema):
    detail: str
    code: str
    params: Optional[Dict[str, Any]] = None


# ============================================================================
# AUTHENTICATION SCHEMAS
# ============================================================================

class TokenRequest(BaseModel):
    username: str
    password: str


class TokenResponse(BaseSchema):
    # When the account has MFA enabled, login returns only mfa_required/mfa_token;
    # the client then exchanges the token + TOTP code at /auth/mfa/login.
    access_token: Optional[str] = None
    refresh_token: Optional[str] = None
    token_type: str = "bearer"
    expires_in: Optional[int] = None
    mfa_required: bool = False
    mfa_token: Optional[str] = None


class MFALoginRequest(BaseModel):
    mfa_token: str
    code: str = Field(pattern=r'^(\d{6}|[0-9A-Fa-f]{8})$')


class LogoutRequest(BaseModel):
    refresh_token: Optional[str] = None


class PermissionsResponse(BaseSchema):
    roles: List[str]
    permissions: Dict[str, List[str]]
    is_superuser: bool = False


class RefreshTokenRequest(BaseModel):
    refresh_token: str


class RefreshTokenResponse(BaseSchema):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    refresh_token: Optional[str] = None  # set when the refresh token is rotated


class UserCreate(BaseModel):
    email: EmailStr
    username: str = Field(min_length=3, max_length=50)
    password: str = Field(min_length=12, max_length=128)
    full_name: Optional[str] = Field(default=None, max_length=200)
    tenant_id: Optional[UUID] = None  # customer user; they only see that tenant's data


class TenantCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class UserUpdate(BaseModel):
    email: Optional[EmailStr] = None
    full_name: Optional[str] = Field(default=None, max_length=200)
    is_active: Optional[bool] = None


class UserResponse(BaseSchema):
    id: UUID
    tenant_id: Optional[UUID] = None
    email: str
    username: str
    full_name: Optional[str] = None
    is_active: bool
    is_superuser: bool
    mfa_enabled: bool
    last_login: Optional[datetime] = None
    created_at: datetime


class MFAEnableResponse(BaseSchema):
    secret: str
    qr_code: str  # otpauth:// provisioning URI
    qr_code_image: Optional[str] = None  # data:image/png;base64,... rendering of qr_code
    backup_codes: List[str]


class MFAVerifyRequest(BaseModel):
    # 6-digit TOTP code or an 8-character backup code.
    code: str = Field(pattern=r'^(\d{6}|[0-9A-Fa-f]{8})$')


class APIKeyCreate(BaseModel):
    name: str = Field(max_length=100)
    # resource:action, e.g. "topology:read", "*:read", "*:*". Required: no implicit full access.
    scopes: List[str] = Field(min_length=1, max_length=50)
    expires_at: Optional[datetime] = None

    @field_validator("scopes")
    @classmethod
    def _valid_scopes(cls, scopes: List[str]) -> List[str]:
        from app.core.permissions import RESOURCES, SCOPE_PATTERN

        for scope in scopes:
            match = SCOPE_PATTERN.match(scope)
            if not match or (match.group(1) != "*" and match.group(1) not in RESOURCES):
                raise ValueError(f"Invalid scope '{scope}'. Use resource:action, e.g. topology:read, *:read, *:*")
        return sorted(set(scopes))


class APIKeyResponse(BaseSchema):
    id: UUID
    name: str
    key_prefix: str
    scopes: List[str]
    expires_at: Optional[datetime] = None
    created_at: datetime


class APIKeyCreateResponse(APIKeyResponse):
    key: str


class RoleCreate(BaseModel):
    name: str = Field(min_length=1, max_length=50)
    description: Optional[str] = None
    permissions: Dict[str, List[str]] = Field(default_factory=dict)


class RoleUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=50)
    description: Optional[str] = None
    permissions: Optional[Dict[str, List[str]]] = None


class PasswordChangeRequest(BaseModel):
    current_password: str
    new_password: str


class RoleResponse(BaseSchema):
    id: UUID
    name: str
    description: Optional[str] = None
    permissions: Dict[str, Any]
    created_at: datetime


# ============================================================================
# TOPOLOGY SCHEMAS
# ============================================================================

class NodeType(str, Enum):
    ROUTER = "router"
    SWITCH = "switch"
    SERVER = "server"
    VM = "vm"
    CONTAINER = "container"
    VPC = "vpc"
    SUBNET = "subnet"
    GATEWAY = "gateway"
    FIREWALL = "firewall"
    CLOUD_RESOURCE = "cloud_resource"


class ConnectionType(str, Enum):
    ETHERNET = "ethernet"
    FIBER = "fiber"
    WIRELESS = "wireless"
    VPN = "vpn"
    TUNNEL = "tunnel"
    LOGICAL = "logical"


class NodeStatus(str, Enum):
    ONLINE = "online"
    OFFLINE = "offline"
    DEGRADED = "degraded"
    MAINTENANCE = "maintenance"
    UNKNOWN = "unknown"


class ConnectionStatus(str, Enum):
    UP = "up"
    DOWN = "down"
    DEGRADED = "degraded"


class NodeCreate(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    name: str = Field(max_length=200)
    node_type: NodeType
    vendor: Optional[str] = Field(default=None, max_length=100)
    model: Optional[str] = Field(default=None, max_length=100)
    os_version: Optional[str] = Field(default=None, max_length=100)
    management_ip: Optional[str] = Field(default=None, pattern=r'^(\d{1,3}\.){3}\d{1,3}$')
    location: Optional[str] = Field(default=None, max_length=200)
    rack: Optional[str] = Field(default=None, max_length=50)
    metadata_: Dict[str, Any] = MetadataIn()
    labels: List[str] = Field(default_factory=list)


class NodeUpdate(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    name: Optional[str] = Field(default=None, max_length=200)
    vendor: Optional[str] = Field(default=None, max_length=100)
    model: Optional[str] = Field(default=None, max_length=100)
    os_version: Optional[str] = Field(default=None, max_length=100)
    management_ip: Optional[str] = Field(default=None, pattern=r'^(\d{1,3}\.){3}\d{1,3}$')
    location: Optional[str] = Field(default=None, max_length=200)
    rack: Optional[str] = Field(default=None, max_length=50)
    metadata_: Optional[Dict[str, Any]] = Field(default=None, alias="metadata")
    labels: Optional[List[str]] = None
    status: Optional[NodeStatus] = None


class NodeResponse(BaseSchema):
    id: UUID
    name: str
    node_type: NodeType
    vendor: Optional[str] = None
    model: Optional[str] = None
    os_version: Optional[str] = None
    management_ip: Optional[str] = None
    location: Optional[str] = None
    rack: Optional[str] = None
    status: NodeStatus
    metadata: Dict[str, Any] = MetadataOut()
    labels: List[str]
    created_by: Optional[UUID] = None
    created_at: datetime
    updated_at: datetime


class SnmpConfigIn(BaseModel):
    """Write-only: credentials are encrypted at rest and never returned."""

    version: Literal["2c", "3"] = "2c"
    community: Optional[str] = Field(default=None, min_length=1, max_length=100)
    username: Optional[str] = Field(default=None, max_length=100)
    auth_key: Optional[str] = Field(default=None, min_length=8, max_length=200)
    priv_key: Optional[str] = Field(default=None, min_length=8, max_length=200)

    @model_validator(mode="after")
    def _check(self):
        if self.version == "2c" and not self.community:
            raise ValueError("community is required for SNMP v2c")
        if self.version == "3" and not self.username:
            raise ValueError("username is required for SNMP v3")
        if self.version == "3" and self.priv_key and not self.auth_key:
            raise ValueError("priv_key needs auth_key (authPriv)")
        return self


class SshConfigIn(BaseModel):
    """Write-only login for config backup; encrypted at rest, never returned."""

    username: str = Field(min_length=1, max_length=100)
    password: Optional[str] = Field(default=None, min_length=1, max_length=200)
    private_key: Optional[str] = Field(default=None, min_length=20, max_length=20000)
    port: int = Field(default=22, ge=1, le=65535)

    @model_validator(mode="after")
    def _one_secret(self):
        if bool(self.password) == bool(self.private_key):
            raise ValueError("provide exactly one of password or private_key")
        return self


class DiscoverRequest(BaseModel):
    cidr: str = Field(max_length=50)
    snmp: SnmpConfigIn


class SnmpStatusResponse(BaseModel):
    configured: bool
    version: Optional[str] = None


class PollResultResponse(BaseModel):
    reachable: bool
    metrics_recorded: int
    links_discovered: int = 0
    error: Optional[str] = None


class NodeDetailResponse(NodeResponse):
    connections: List["ConnectionResponse"] = Field(default_factory=list)


class ConnectionCreate(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    source_node_id: UUID
    target_node_id: UUID
    source_interface: Optional[str] = Field(default=None, max_length=100)
    target_interface: Optional[str] = Field(default=None, max_length=100)
    connection_type: ConnectionType = ConnectionType.ETHERNET
    bandwidth_mbps: Optional[int] = Field(default=None, ge=1)
    latency_ms: Optional[float] = Field(default=None, ge=0)
    metadata_: Dict[str, Any] = MetadataIn()


class ConnectionResponse(BaseSchema):
    id: UUID
    source_node_id: UUID
    target_node_id: UUID
    source_interface: Optional[str] = None
    target_interface: Optional[str] = None
    connection_type: ConnectionType
    bandwidth_mbps: Optional[int] = None
    latency_ms: Optional[float] = None
    status: ConnectionStatus
    metadata: Dict[str, Any] = MetadataOut()
    created_at: datetime
    updated_at: datetime


class TopologyGraph(BaseSchema):
    nodes: List[NodeResponse]
    edges: List[ConnectionResponse]


class PathResponse(BaseSchema):
    path: List[UUID]
    total_latency_ms: float
    total_bandwidth_mbps: int
    hops: int


class NodeStatusResponse(BaseSchema):
    node_id: UUID
    status: NodeStatus
    last_check: datetime
    response_time_ms: Optional[float] = None
    uptime_percentage: Optional[float] = None


class TopologyFilters(BaseModel):
    node_types: Optional[List[NodeType]] = None
    status: Optional[List[NodeStatus]] = None
    include_connections: bool = True
    depth: int = Field(default=3, ge=1, le=10)


# ============================================================================
# IPAM SCHEMAS
# ============================================================================

class NetworkCreate(BaseModel):
    name: str = Field(max_length=200)
    cidr: str
    description: Optional[str] = None
    vlan_id: Optional[int] = Field(default=None, ge=1, le=4094)
    vrf_name: Optional[str] = Field(default=None, max_length=100)


class NetworkUpdate(BaseModel):
    name: Optional[str] = Field(default=None, max_length=200)
    description: Optional[str] = None
    vlan_id: Optional[int] = Field(default=None, ge=1, le=4094)
    vrf_name: Optional[str] = Field(default=None, max_length=100)


class NetworkResponse(BaseSchema):
    id: UUID
    name: str
    cidr: str
    version: int
    description: Optional[str] = None
    vlan_id: Optional[int] = None
    vrf_name: Optional[str] = None
    created_by: Optional[UUID] = None
    created_at: datetime
    updated_at: datetime


class NetworkDetailResponse(NetworkResponse):
    subnets: List["SubnetResponse"] = Field(default_factory=list)


class SubnetCreate(BaseModel):
    network_id: UUID
    parent_subnet_id: Optional[UUID] = None
    name: str = Field(max_length=200)
    cidr: str
    gateway_ip: Optional[str] = Field(default=None, pattern=r'^(\d{1,3}\.){3}\d{1,3}$')
    vlan_id: Optional[int] = Field(default=None, ge=1, le=4094)
    vrf_name: Optional[str] = Field(default=None, max_length=100)
    purpose: Optional[str] = Field(default=None, max_length=100)
    description: Optional[str] = None


class SubnetResponse(BaseSchema):
    id: UUID
    network_id: UUID
    parent_subnet_id: Optional[UUID] = None
    name: str
    cidr: str
    version: int
    gateway_ip: Optional[str] = None
    broadcast_ip: Optional[str] = None
    vlan_id: Optional[int] = None
    vrf_name: Optional[str] = None
    purpose: Optional[str] = None
    is_reserved: bool
    created_by: Optional[UUID] = None
    created_at: datetime
    updated_at: datetime


class SubnetListResponse(BaseSchema):
    subnets: List[SubnetResponse]


class SubnetUtilizationResponse(BaseSchema):
    subnet_id: UUID
    name: str
    cidr: str
    total_hosts: int
    allocated_count: int
    reserved_count: int
    available_count: int
    utilization_pct: float


class IPAllocateRequest(BaseModel):
    ip_address: Optional[str] = Field(default=None, pattern=r'^(\d{1,3}\.){3}\d{1,3}$')
    allocation_type: Optional[Literal["static", "dhcp", "reserved"]] = None
    hostname: Optional[str] = Field(default=None, max_length=255)
    mac_address: Optional[str] = Field(default=None, pattern=r'^([0-9A-Fa-f]{2}[:-]){5}([0-9A-Fa-f]{2})$')
    node_id: Optional[UUID] = None
    description: Optional[str] = None


class IPAddressResponse(BaseSchema):
    id: UUID
    subnet_id: UUID
    ip_address: str
    version: int
    status: Literal["available", "allocated", "reserved", "conflict"]
    allocation_type: Optional[str] = None
    hostname: Optional[str] = None
    mac_address: Optional[str] = None
    node_id: Optional[UUID] = None
    description: Optional[str] = None
    allocated_by: Optional[UUID] = None
    allocated_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime


class IPAddressListResponse(BaseSchema):
    addresses: List[IPAddressResponse]


class IPAddressUpdate(BaseModel):
    status: Optional[Literal["available", "allocated", "reserved", "conflict"]] = None
    hostname: Optional[str] = Field(default=None, max_length=255)
    description: Optional[str] = None


class CIDRCalculationRequest(BaseModel):
    cidr: str
    subnet_count: Optional[int] = Field(default=None, ge=1)
    hosts_per_subnet: Optional[int] = Field(default=None, ge=1)


class CIDRCalculationResponse(BaseSchema):
    network_address: str
    broadcast_address: str
    first_host: str
    last_host: str
    total_hosts: int
    usable_hosts: int
    subnet_mask: str
    wildcard_mask: str
    subnets: List[Dict[str, Any]] = Field(default_factory=list)


# ============================================================================
# MONITORING SCHEMAS
# ============================================================================

class MetricQueryRequest(BaseModel):
    node_ids: Optional[List[UUID]] = None
    metric_names: Optional[List[str]] = None
    start: datetime
    end: datetime
    step: str = "1m"


class MetricQueryResponse(BaseSchema):
    results: List[Dict[str, Any]]


class NodeHealthResponse(BaseSchema):
    node_id: UUID
    health_score: float = Field(ge=0, le=100)
    status: str
    metrics: Dict[str, Any]
    issues: List[Dict[str, Any]]


class AlertRuleCreate(BaseModel):
    name: str = Field(max_length=200)
    description: Optional[str] = None
    metric_name: str
    condition: Literal["gt", "lt", "gte", "lte", "eq", "neq"]
    threshold: float
    duration_seconds: int = 60
    severity: Literal["info", "warning", "critical"] = "warning"
    labels: Dict[str, Any] = Field(default_factory=dict)
    annotations: Dict[str, Any] = Field(default_factory=dict)


class AlertRuleUpdate(BaseModel):
    """All fields optional: PATCH changes only what is sent."""

    name: Optional[str] = Field(default=None, max_length=200)
    description: Optional[str] = None
    metric_name: Optional[str] = None
    condition: Optional[Literal["gt", "lt", "gte", "lte", "eq", "neq"]] = None
    threshold: Optional[float] = None
    duration_seconds: Optional[int] = Field(default=None, ge=1)
    severity: Optional[Literal["info", "warning", "critical"]] = None
    labels: Optional[Dict[str, Any]] = None
    annotations: Optional[Dict[str, Any]] = None
    is_enabled: Optional[bool] = None


class AlertRuleResponse(BaseSchema):
    id: UUID
    name: str
    metric_name: str
    condition: str
    threshold: float
    duration_seconds: int = 60
    severity: str
    is_enabled: bool
    created_by: Optional[UUID] = None
    created_at: datetime
    updated_at: datetime


class AlertRuleListResponse(BaseSchema):
    rules: List[AlertRuleResponse]


class AlertResponse(BaseSchema):
    id: UUID
    rule_id: Optional[UUID] = None
    node_id: Optional[UUID] = None
    metric_name: Optional[str] = None
    current_value: Optional[float] = None
    threshold: Optional[float] = None
    severity: str
    status: Literal["firing", "acknowledged", "resolved"]
    labels: Dict[str, Any]
    annotations: Dict[str, Any]
    starts_at: datetime
    acknowledged_at: Optional[datetime] = None
    acknowledged_by: Optional[UUID] = None
    resolved_at: Optional[datetime] = None


class AlertListResponse(BaseSchema):
    alerts: List[AlertResponse]


class MetricDefinitionResponse(BaseSchema):
    id: UUID
    name: str
    display_name: Optional[str] = None
    unit: Optional[str] = None
    metric_type: str
    description: Optional[str] = None
    retention_days: int


class MetricDefinitionListResponse(BaseSchema):
    definitions: List[MetricDefinitionResponse]


# ============================================================================
# SECURITY SCHEMAS
# ============================================================================

class SecurityEventResponse(BaseSchema):
    id: int
    event_type: str
    source_ip: Optional[str] = None
    destination_ip: Optional[str] = None
    source_port: Optional[int] = None
    destination_port: Optional[int] = None
    protocol: Optional[str] = None
    severity: Literal["low", "medium", "high", "critical"]
    confidence: float
    detection_method: Optional[str] = None
    rule_id: Optional[UUID] = None
    node_id: Optional[UUID] = None
    detected_at: datetime


class SecurityEventListResponse(BaseSchema):
    events: List[SecurityEventResponse]


class SecurityAlertResponse(BaseSchema):
    id: UUID
    title: str
    description: Optional[str] = None
    severity: Literal["low", "medium", "high", "critical"]
    status: Literal["open", "investigating", "acknowledged", "resolved", "false_positive"]
    source_events: List[int]
    affected_nodes: List[UUID]
    mitre_tactics: List[str]
    mitre_techniques: List[str]
    assigned_to: Optional[UUID] = None
    created_at: datetime
    updated_at: datetime
    resolved_at: Optional[datetime] = None


class SecurityAlertListResponse(BaseSchema):
    alerts: List[SecurityAlertResponse]


class SecurityAlertUpdate(BaseModel):
    status: Optional[Literal["open", "investigating", "acknowledged", "resolved", "false_positive"]] = None
    assigned_to: Optional[UUID] = None


class DetectionRuleCreate(BaseModel):
    name: str = Field(max_length=200)
    description: Optional[str] = None
    rule_type: Literal["threshold", "pattern", "behavioral", "ml"]
    query: str
    severity: Literal["low", "medium", "high", "critical"] = "medium"
    mitre_technique: Optional[str] = None


class DetectionRuleUpdate(BaseModel):
    name: Optional[str] = Field(default=None, max_length=200)
    description: Optional[str] = None
    rule_type: Optional[Literal["threshold", "pattern", "behavioral", "ml"]] = None
    query: Optional[str] = None
    severity: Optional[Literal["low", "medium", "high", "critical"]] = None
    mitre_technique: Optional[str] = None
    is_enabled: Optional[bool] = None


class DetectionRuleResponse(BaseSchema):
    id: UUID
    name: str
    rule_type: str
    severity: str
    is_enabled: bool
    created_by: Optional[UUID] = None
    created_at: datetime


class DetectionRuleListResponse(BaseSchema):
    rules: List[DetectionRuleResponse]


# ============================================================================
# DIAGNOSTICS SCHEMAS
# ============================================================================

class DiagnosticCheckResponse(BaseSchema):
    id: UUID
    name: str
    display_name: Optional[str] = None
    category: Optional[str] = None
    description: Optional[str] = None
    check_type: str
    parameters: Dict[str, Any]
    timeout_seconds: int
    is_enabled: bool


class DiagnosticCheckCreate(BaseModel):
    name: str = Field(max_length=100)
    display_name: Optional[str] = Field(default=None, max_length=200)
    category: Optional[str] = Field(default=None, max_length=50)
    description: Optional[str] = None
    check_type: Literal["ping", "traceroute", "dns_lookup", "port_check", "snmp", "api"]
    parameters: Dict[str, Any] = Field(default_factory=dict)
    timeout_seconds: int = Field(default=30, ge=1, le=300)
    is_enabled: bool = True


class DiagnosticCheckListResponse(BaseSchema):
    checks: List[DiagnosticCheckResponse]


class DiagnosticRunCreate(BaseModel):
    name: Optional[str] = Field(default=None, max_length=200)
    description: Optional[str] = None
    source_node_id: Optional[UUID] = None
    target_node_id: Optional[UUID] = None
    target_ip: Optional[str] = Field(default=None, pattern=r'^(\d{1,3}\.){3}\d{1,3}$')
    target_port: Optional[int] = Field(default=None, ge=1, le=65535)
    check_ids: List[UUID] = Field(default_factory=list)


class DiagnosticRunResponse(BaseSchema):
    id: UUID
    name: Optional[str] = None
    status: Literal["pending", "running", "completed", "failed"]
    created_at: datetime
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    target_ip: Optional[str] = None
    target_port: Optional[int] = None
    target_node_id: Optional[UUID] = None


class DiagnosticRunDetailResponse(DiagnosticRunResponse):
    description: Optional[str] = None
    source_node_id: Optional[UUID] = None
    target_node_id: Optional[UUID] = None
    target_ip: Optional[str] = None
    target_port: Optional[int] = None
    results: List["DiagnosticResultResponse"] = Field(default_factory=list)
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None


class DiagnosticResultResponse(BaseSchema):
    id: UUID
    check_id: UUID
    status: Optional[Literal["pass", "fail", "warning", "skipped"]] = None
    output: Optional[str] = None
    evidence: Dict[str, Any]
    duration_ms: Optional[int] = None


class DiagnosticReportResponse(BaseSchema):
    id: UUID
    run_id: UUID
    problem_summary: str
    root_cause: Optional[str] = None
    evidence: Dict[str, Any]
    affected_nodes: List[UUID]
    severity: Optional[Literal["low", "medium", "high", "critical"]] = None
    recommended_solution: Optional[str] = None
    confidence_score: Optional[float] = Field(default=None, ge=0, le=100)
    generated_by: Optional[Literal["auto", "ai_assistant", "manual"]] = None
    created_at: datetime


class ConnectivityTestRequest(BaseModel):
    source: UUID
    target: UUID
    port: Optional[int] = Field(default=None, ge=1, le=65535)
    protocol: Literal["tcp", "udp", "icmp"] = "tcp"


class ConnectivityTestResponse(BaseSchema):
    success: bool
    latency_ms: Optional[float] = None
    path: List[UUID]
    hops: int
    error: Optional[str] = None


# ============================================================================
# AI ASSISTANT SCHEMAS
# ============================================================================

class ConversationCreate(BaseModel):
    title: Optional[str] = Field(default=None, max_length=300)
    model: Optional[str] = Field(default=None, max_length=100)


class ConversationResponse(BaseSchema):
    id: UUID
    title: Optional[str] = None
    model: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class ConversationDetailResponse(ConversationResponse):
    messages: List["MessageResponse"] = Field(default_factory=list)


class ConversationListResponse(BaseSchema):
    conversations: List[ConversationResponse]


class MessageCreate(BaseModel):
    content: str


class MessageResponse(BaseSchema):
    id: UUID
    role: Literal["user", "assistant", "tool"]
    content: Optional[str] = None
    tool_calls: List[Dict[str, Any]] = Field(default_factory=list)
    tool_results: List[Dict[str, Any]] = Field(default_factory=list)
    tokens_used: Optional[int] = None
    model: Optional[str] = None
    created_at: datetime


class AIPendingActionResponse(BaseSchema):
    id: UUID
    conversation_id: Optional[UUID] = None
    requested_by: Optional[UUID] = None
    source: str
    tool_name: str
    arguments: Dict[str, Any]
    summary: str
    status: str
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    resolved_by: Optional[UUID] = None
    created_at: datetime
    expires_at: Optional[datetime] = None
    resolved_at: Optional[datetime] = None


class LogRuleCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    pattern: str = Field(min_length=1, max_length=200, description="Text to look for; * = any text, ? = one character; case-insensitive")
    max_severity: Optional[int] = Field(default=None, ge=0, le=7, description="Only messages at least this severe (0 emergency .. 7 debug)")
    min_count: int = Field(default=1, ge=1, le=100000)
    window_seconds: int = Field(default=300, ge=10, le=86400)
    alert_severity: Literal["info", "warning", "critical"] = "warning"

    @field_validator("pattern")
    @classmethod
    def _pattern(cls, value: str) -> str:
        from app.services.logrules import validate_pattern

        return validate_pattern(value)


class LogRuleUpdate(BaseModel):
    pattern: Optional[str] = Field(default=None, max_length=200)
    max_severity: Optional[int] = Field(default=None, ge=0, le=7)
    min_count: Optional[int] = Field(default=None, ge=1, le=100000)
    window_seconds: Optional[int] = Field(default=None, ge=10, le=86400)
    alert_severity: Optional[Literal["info", "warning", "critical"]] = None
    is_enabled: Optional[bool] = None

    @field_validator("pattern")
    @classmethod
    def _pattern(cls, value):
        from app.services.logrules import validate_pattern

        return None if value is None else validate_pattern(value)


class ChannelCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    kind: Literal["webhook", "slack"] = "webhook"
    url: str = Field(min_length=8, max_length=2000)
    min_severity: Literal["info", "warning", "critical"] = "warning"


class ChannelUpdate(BaseModel):
    url: Optional[str] = Field(default=None, min_length=8, max_length=2000)
    min_severity: Optional[Literal["info", "warning", "critical"]] = None
    is_enabled: Optional[bool] = None


class MaintenanceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    node_id: Optional[UUID] = None  # null = the whole installation
    starts_at: datetime
    ends_at: datetime

    @model_validator(mode="after")
    def _ordered(self):
        if self.ends_at <= self.starts_at:
            raise ValueError("ends_at must be after starts_at")
        if self.ends_at - self.starts_at > timedelta(days=30):
            raise ValueError("a maintenance window can last at most 30 days")
        return self


class SelfApprovalSetting(BaseModel):
    enabled: bool


class ActionDecision(BaseModel):
    reason: Optional[str] = Field(default=None, max_length=500)


class AIToolResponse(BaseSchema):
    id: UUID
    name: str
    description: str
    parameters_schema: Dict[str, Any]
    return_schema: Optional[Dict[str, Any]] = None
    is_destructive: bool
    requires_approval: bool
    category: str
    is_enabled: bool


class AIToolListResponse(BaseSchema):
    tools: List[AIToolResponse]


# ============================================================================
# AUTOMATION SCHEMAS
# ============================================================================

class AutomationJobCreate(BaseModel):
    name: str = Field(max_length=200)
    description: Optional[str] = None
    job_type: Literal["diagnostic", "validation", "alert_generation", "connectivity_test", "report_generation"]
    schedule_cron: Optional[str] = None
    parameters: Dict[str, Any] = Field(default_factory=dict)
    target_nodes: List[UUID] = Field(default_factory=list)
    requires_approval: bool = False
    dry_run_by_default: bool = True


class AutomationJobUpdate(BaseModel):
    name: Optional[str] = Field(default=None, max_length=200)
    description: Optional[str] = None
    job_type: Optional[Literal["diagnostic", "validation", "alert_generation", "connectivity_test", "report_generation"]] = None
    schedule_cron: Optional[str] = None
    parameters: Optional[Dict[str, Any]] = None
    target_nodes: Optional[List[UUID]] = None
    requires_approval: Optional[bool] = None
    dry_run_by_default: Optional[bool] = None
    is_enabled: Optional[bool] = None


class AutomationJobResponse(BaseSchema):
    id: UUID
    name: str
    job_type: str
    schedule_cron: Optional[str] = None
    is_enabled: bool
    requires_approval: bool
    dry_run_by_default: bool
    created_by: Optional[UUID] = None
    created_at: datetime
    updated_at: datetime


class AutomationJobListResponse(BaseSchema):
    jobs: List[AutomationJobResponse]


class AutomationRunCreate(BaseModel):
    parameters: Dict[str, Any] = Field(default_factory=dict)
    dry_run: bool = True


class AutomationRunResponse(BaseSchema):
    id: UUID
    job_id: UUID
    status: Literal["pending", "waiting_approval", "running", "completed", "failed", "cancelled"]
    trigger_type: Literal["manual", "scheduled", "event_driven"]
    dry_run: bool
    approval_requested_at: Optional[datetime] = None
    approved_at: Optional[datetime] = None
    approved_by: Optional[UUID] = None
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    result_summary: Optional[str] = None
    error_message: Optional[str] = None
    parameters: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class AutomationRunDetailResponse(AutomationRunResponse):
    job: AutomationJobResponse


class AutomationRunListResponse(BaseSchema):
    runs: List[AutomationRunResponse]


class ApprovalRequestResponse(BaseSchema):
    id: UUID
    run_id: UUID
    requested_by: Optional[UUID] = None
    approvers: List[UUID]
    approval_type: Literal["any", "all", "majority"]
    status: Literal["pending", "approved", "rejected", "expired"]
    expires_at: Optional[datetime] = None
    created_at: datetime


# ============================================================================
# SIMULATION SCHEMAS
# ============================================================================

class SimulationTopologyCreate(BaseModel):
    name: str = Field(max_length=200)
    description: Optional[str] = None
    topology_definition: Dict[str, Any]
    engine: Literal["docker", "mininet"] = "docker"


class SimulationTopologyResponse(BaseSchema):
    id: UUID
    name: str
    description: Optional[str] = None
    engine: str
    status: Literal["defined", "deploying", "running", "stopped", "error"]
    topology_definition: Dict[str, Any]
    deploy_details: Dict[str, Any] = Field(default_factory=dict)
    error_message: Optional[str] = None
    deployed_at: Optional[datetime] = None
    created_at: datetime
    updated_at: Optional[datetime] = None


class SimulationTopologyListResponse(BaseSchema):
    topologies: List[SimulationTopologyResponse]
    total: int = 0


class ImpairmentCreate(BaseModel):
    type: Literal["latency", "packet_loss", "bandwidth_limit", "partition"]
    target: Dict[str, Any]
    parameters: Dict[str, Any] = Field(default_factory=dict)


class ImpairmentResponse(BaseSchema):
    id: UUID
    topology_id: Optional[UUID] = None
    type: str
    target: Dict[str, Any]
    parameters: Dict[str, Any]
    active: bool
    created_at: Optional[datetime] = None
    removed_at: Optional[datetime] = None


# ============================================================================
# CLOUD SCHEMAS
# ============================================================================

class CloudProviderCreate(BaseModel):
    name: str = Field(max_length=100)
    provider_type: Literal["aws", "azure", "gcp", "simulated"]
    region: Optional[str] = Field(default=None, max_length=100)
    credentials_ref: Optional[str] = Field(default=None, max_length=200)
    is_simulated: bool = False
    config: Dict[str, Any] = Field(default_factory=dict)


class CloudProviderResponse(BaseSchema):
    id: UUID
    name: str
    provider_type: str
    region: Optional[str] = None
    is_simulated: bool
    is_active: bool
    created_by: Optional[UUID] = None
    created_at: datetime
    updated_at: datetime


class CloudProviderListResponse(BaseSchema):
    providers: List[CloudProviderResponse]


class CloudResourceResponse(BaseSchema):
    id: UUID
    provider_id: UUID
    resource_type: str
    resource_id: str
    name: Optional[str] = None
    region: Optional[str] = None
    properties: Dict[str, Any]
    tags: Dict[str, Any]
    node_id: Optional[UUID] = None
    last_synced_at: datetime


class CloudResourceListResponse(BaseSchema):
    resources: List[CloudResourceResponse]


# ============================================================================
# AUDIT SCHEMAS
# ============================================================================

class AuditLogResponse(BaseSchema):
    id: int
    user_id: Optional[UUID] = None
    action: str
    resource_type: Optional[str] = None
    resource_id: Optional[UUID] = None
    old_values: Optional[Dict[str, Any]] = None
    new_values: Optional[Dict[str, Any]] = None
    ip_address: Optional[str] = None
    status: Optional[str] = None
    created_at: datetime


class AuditLogListResponse(BaseSchema):
    logs: List[AuditLogResponse]


# ============================================================================
# FORWARD REFERENCES
# ============================================================================

NodeDetailResponse.model_rebuild()
ConnectionResponse.model_rebuild()
NetworkDetailResponse.model_rebuild()
SubnetResponse.model_rebuild()
DiagnosticRunDetailResponse.model_rebuild()
DiagnosticResultResponse.model_rebuild()
ConversationDetailResponse.model_rebuild()
MessageResponse.model_rebuild()
AutomationRunDetailResponse.model_rebuild()