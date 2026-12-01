import enum
from datetime import datetime, timezone
from typing import Optional, List
from uuid import UUID, uuid4
from sqlalchemy import (
    String, Text, Integer, Boolean, DateTime, ForeignKey, Enum, Index, UniqueConstraint,
    JSON, ARRAY, Float, func, text
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID, INET, CIDR, MACADDR, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship, declarative_base
from app.core.database import Base


def ValueEnum(enum_cls):
    """Postgres ENUM column that stores the enum *value* (e.g. 'router'), not the
    member name ('ROUTER'). This matches the types created by the Alembic migration
    and the API schemas; SQLAlchemy's default would persist the upper-case names."""
    return Enum(
        enum_cls,
        values_callable=lambda cls: [member.value for member in cls],
        validate_strings=True,
    )


class UserRoleEnum(str, enum.Enum):
    ADMIN = "admin"
    NETWORK_ENGINEER = "network_engineer"
    SECURITY_ANALYST = "security_analyst"
    OPERATOR = "operator"
    VIEWER = "viewer"


class NodeTypeEnum(str, enum.Enum):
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


class NodeStatusEnum(str, enum.Enum):
    ONLINE = "online"
    OFFLINE = "offline"
    DEGRADED = "degraded"
    MAINTENANCE = "maintenance"
    UNKNOWN = "unknown"


class ConnectionTypeEnum(str, enum.Enum):
    ETHERNET = "ethernet"
    FIBER = "fiber"
    WIRELESS = "wireless"
    VPN = "vpn"
    TUNNEL = "tunnel"
    LOGICAL = "logical"


class ConnectionStatusEnum(str, enum.Enum):
    UP = "up"
    DOWN = "down"
    DEGRADED = "degraded"


class IPStatusEnum(str, enum.Enum):
    AVAILABLE = "available"
    ALLOCATED = "allocated"
    RESERVED = "reserved"
    CONFLICT = "conflict"


class AllocationTypeEnum(str, enum.Enum):
    STATIC = "static"
    DHCP = "dhcp"
    SLAAC = "slaac"
    RESERVED = "reserved"


class AlertSeverityEnum(str, enum.Enum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class AlertStatusEnum(str, enum.Enum):
    FIRING = "firing"
    ACKNOWLEDGED = "acknowledged"
    RESOLVED = "resolved"


class AlertConditionEnum(str, enum.Enum):
    GT = "gt"
    LT = "lt"
    GTE = "gte"
    LTE = "lte"
    EQ = "eq"
    NEQ = "neq"


class SecurityEventSeverityEnum(str, enum.Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class SecurityAlertStatusEnum(str, enum.Enum):
    OPEN = "open"
    INVESTIGATING = "investigating"
    ACKNOWLEDGED = "acknowledged"
    RESOLVED = "resolved"
    FALSE_POSITIVE = "false_positive"


class DetectionRuleTypeEnum(str, enum.Enum):
    THRESHOLD = "threshold"
    PATTERN = "pattern"
    BEHAVIORAL = "behavioral"
    ML = "ml"


class DiagnosticCheckTypeEnum(str, enum.Enum):
    PING = "ping"
    TRACEROUTE = "traceroute"
    DNS_LOOKUP = "dns_lookup"
    PORT_CHECK = "port_check"
    SNMP = "snmp"
    API = "api"


class DiagnosticRunStatusEnum(str, enum.Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class DiagnosticResultStatusEnum(str, enum.Enum):
    PASS = "pass"
    FAIL = "fail"
    WARNING = "warning"
    SKIPPED = "skipped"


class DiagnosticSeverityEnum(str, enum.Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class AIMessageRoleEnum(str, enum.Enum):
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


class AIToolCategoryEnum(str, enum.Enum):
    TOPOLOGY = "topology"
    IPAM = "ipam"
    MONITORING = "monitoring"
    SECURITY = "security"
    DIAGNOSTICS = "diagnostics"
    CLOUD = "cloud"
    AUTOMATION = "automation"


class AutomationJobTypeEnum(str, enum.Enum):
    DIAGNOSTIC = "diagnostic"
    VALIDATION = "validation"
    ALERT_GENERATION = "alert_generation"
    CONNECTIVITY_TEST = "connectivity_test"
    REPORT_GENERATION = "report_generation"


class AutomationRunStatusEnum(str, enum.Enum):
    PENDING = "pending"
    WAITING_APPROVAL = "waiting_approval"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class AutomationTriggerTypeEnum(str, enum.Enum):
    MANUAL = "manual"
    SCHEDULED = "scheduled"
    EVENT_DRIVEN = "event_driven"


class ApprovalStatusEnum(str, enum.Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"


class ApprovalTypeEnum(str, enum.Enum):
    ANY = "any"
    ALL = "all"
    MAJORITY = "majority"


class SimulationEngineEnum(str, enum.Enum):
    DOCKER = "docker"
    MININET = "mininet"


class SimulationStatusEnum(str, enum.Enum):
    DEFINED = "defined"
    DEPLOYING = "deploying"
    RUNNING = "running"
    STOPPED = "stopped"
    ERROR = "error"


class ImpairmentTypeEnum(str, enum.Enum):
    LATENCY = "latency"
    PACKET_LOSS = "packet_loss"
    BANDWIDTH_LIMIT = "bandwidth_limit"
    PARTITION = "partition"


class CloudProviderTypeEnum(str, enum.Enum):
    AWS = "aws"
    AZURE = "azure"
    GCP = "gcp"
    SIMULATED = "simulated"


class AuditActionEnum(str, enum.Enum):
    CREATE = "create"
    UPDATE = "update"
    DELETE = "delete"
    LOGIN = "login"
    LOGOUT = "logout"
    ACCESS = "access"
    EXPORT = "export"
    IMPORT = "import"
    APPROVE = "approve"
    REJECT = "reject"
    SYNC = "sync"


# ============================================================================
# USERS & AUTHENTICATION
# ============================================================================

class MetricRollupHourly(Base):
    __tablename__ = "metric_rollups_hourly"

    node_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("network_nodes.id", ondelete="CASCADE"), primary_key=True)
    metric_definition_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("metric_definitions.id", ondelete="CASCADE"), primary_key=True)
    interface: Mapped[str] = mapped_column(String(100), primary_key=True, default="")
    bucket: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    avg_value: Mapped[float] = mapped_column(Float, nullable=False)
    min_value: Mapped[float] = mapped_column(Float, nullable=False)
    max_value: Mapped[float] = mapped_column(Float, nullable=False)
    samples: Mapped[int] = mapped_column(Integer, nullable=False)

    __table_args__ = (
        Index("ix_metric_rollups_bucket", "bucket"),
        Index("ix_metric_rollups_definition", "metric_definition_id"),
    )


class LogRule(Base):
    """Syslog pattern -> alert (see services/logrules.py)."""

    __tablename__ = "log_rules"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    pattern: Mapped[str] = mapped_column(String(200), nullable=False)
    max_severity: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)  # syslog 0..7; only this severe or worse
    min_count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    window_seconds: Mapped[int] = mapped_column(Integer, default=300, nullable=False)
    alert_severity: Mapped[str] = mapped_column(String(20), default="warning", nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)


class NotificationChannel(Base):
    """Where new alerts are sent. The URL is a secret (webhooks grant posting rights) and is stored encrypted."""

    __tablename__ = "notification_channels"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)  # webhook | slack
    url_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    host: Mapped[str] = mapped_column(String(255), nullable=False)  # shown in the UI instead of the secret URL
    min_severity: Mapped[str] = mapped_column(String(20), default="warning", nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)


class NotificationLog(Base):
    __tablename__ = "notification_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    channel_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("notification_channels.id", ondelete="CASCADE"), nullable=False, index=True)
    alert_id: Mapped[Optional[UUID]] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    error: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)


class MaintenanceWindow(Base):
    """Planned work: alerts for the node (or everything, when node_id is null) are suppressed meanwhile."""

    __tablename__ = "maintenance_windows"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    node_id: Mapped[Optional[UUID]] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("network_nodes.id", ondelete="CASCADE"), nullable=True, index=True)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_by: Mapped[Optional[UUID]] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)

    __table_args__ = (Index("ix_maintenance_windows_span", "starts_at", "ends_at"),)


class OrgSetting(Base):
    """Installation-wide switches (key -> JSON value)."""

    __tablename__ = "org_settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    updated_by: Mapped[Optional[UUID]] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)


class Tenant(Base):
    """A customer of the MSP running this installation."""

    __tablename__ = "tenants"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(200), unique=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)


class User(Base):
    __tablename__ = "users"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    username: Mapped[str] = mapped_column(String(100), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_superuser: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Set for an MSP customer's users: they only see that tenant's data (see core/tenancy.py).
    tenant_id: Mapped[Optional[UUID]] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("tenants.id"), nullable=True, index=True)
    failed_login_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    locked_until: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    mfa_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    mfa_secret: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    # bcrypt hashes of single-use MFA backup codes
    mfa_backup_codes: Mapped[Optional[List[str]]] = mapped_column(ARRAY(String(100)), nullable=True)
    last_login: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc), nullable=False
    )

    # Relationships
    roles: Mapped[List["UserRole"]] = relationship(
        back_populates="user", cascade="all, delete-orphan", foreign_keys="UserRole.user_id"
    )
    sessions: Mapped[List["Session"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    api_keys: Mapped[List["APIKey"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    created_nodes: Mapped[List["NetworkNode"]] = relationship(back_populates="created_by_user", foreign_keys="NetworkNode.created_by")
    created_networks: Mapped[List["IPNetwork"]] = relationship(back_populates="created_by_user", foreign_keys="IPNetwork.created_by")
    created_subnets: Mapped[List["Subnet"]] = relationship(back_populates="created_by_user", foreign_keys="Subnet.created_by")
    allocated_ips: Mapped[List["IPAddress"]] = relationship(back_populates="allocated_by_user", foreign_keys="IPAddress.allocated_by")
    created_alert_rules: Mapped[List["AlertRule"]] = relationship(back_populates="created_by_user", foreign_keys="AlertRule.created_by")
    acknowledged_alerts: Mapped[List["Alert"]] = relationship(back_populates="acknowledged_by_user", foreign_keys="Alert.acknowledged_by")
    initiated_diagnostics: Mapped[List["DiagnosticRun"]] = relationship(back_populates="initiated_by_user", foreign_keys="DiagnosticRun.initiated_by")
    ai_conversations: Mapped[List["AIConversation"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    created_automation_jobs: Mapped[List["AutomationJob"]] = relationship(back_populates="created_by_user", foreign_keys="AutomationJob.created_by")
    approved_automation_runs: Mapped[List["AutomationRun"]] = relationship(back_populates="approved_by_user", foreign_keys="AutomationRun.approved_by")
    created_cloud_providers: Mapped[List["CloudProvider"]] = relationship(back_populates="created_by_user", foreign_keys="CloudProvider.created_by")
    audit_logs: Mapped[List["AuditLog"]] = relationship(back_populates="user", cascade="all, delete-orphan")


class Role(Base):
    __tablename__ = "roles"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    permissions: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    # Relationships
    user_roles: Mapped[List["UserRole"]] = relationship(back_populates="role")


class UserRole(Base):
    __tablename__ = "user_roles"

    user_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    role_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True)
    assigned_by: Mapped[Optional[UUID]] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    assigned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    # Relationships
    user: Mapped["User"] = relationship(back_populates="roles", foreign_keys=[user_id])
    role: Mapped["Role"] = relationship(back_populates="user_roles")
    assigned_by_user: Mapped[Optional["User"]] = relationship(foreign_keys=[assigned_by])


class APIKey(Base):
    __tablename__ = "api_keys"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    key_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    key_prefix: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    user_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    scopes: Mapped[List[str]] = mapped_column(ARRAY(String), default=list, nullable=False)
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_used_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    # Relationships
    user: Mapped["User"] = relationship(back_populates="api_keys")

    __table_args__ = (Index("ix_api_keys_user_id", "user_id"),)


class Session(Base):
    __tablename__ = "sessions"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    refresh_token_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    user_agent: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ip_address: Mapped[Optional[str]] = mapped_column(INET, nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    # Relationships
    user: Mapped["User"] = relationship(back_populates="sessions")

    __table_args__ = (
        Index("ix_sessions_user_id", "user_id"),
        Index("ix_sessions_expires_at", "expires_at", postgresql_where=text("revoked_at IS NULL")),
    )


# ============================================================================
# NETWORK TOPOLOGY
# ============================================================================

class NetworkNode(Base):
    __tablename__ = "network_nodes"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    node_type: Mapped[NodeTypeEnum] = mapped_column(ValueEnum(NodeTypeEnum), nullable=False, index=True)
    vendor: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    model: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    os_version: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    management_ip: Mapped[Optional[str]] = mapped_column(INET, nullable=True, index=True)
    location: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    rack: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    status: Mapped[NodeStatusEnum] = mapped_column(ValueEnum(NodeStatusEnum), default=NodeStatusEnum.UNKNOWN, nullable=False, index=True)
    metadata_: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    labels: Mapped[List[str]] = mapped_column(ARRAY(String), default=list, nullable=False)
    # Fernet-encrypted JSON (SNMP community / v3 keys). Never returned by the API, never logged.
    tenant_id: Mapped[Optional[UUID]] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("tenants.id"), nullable=True, index=True)
    snmp_config_encrypted: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ssh_config_encrypted: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # config-backup login
    created_by: Mapped[Optional[UUID]] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc), nullable=False
    )

    # Relationships
    created_by_user: Mapped[Optional["User"]] = relationship(back_populates="created_nodes", foreign_keys=[created_by])
    source_connections: Mapped[List["NetworkConnection"]] = relationship(
        back_populates="source_node", foreign_keys="NetworkConnection.source_node_id", cascade="all, delete-orphan"
    )
    target_connections: Mapped[List["NetworkConnection"]] = relationship(
        back_populates="target_node", foreign_keys="NetworkConnection.target_node_id", cascade="all, delete-orphan"
    )
    ip_addresses: Mapped[List["IPAddress"]] = relationship(back_populates="node", foreign_keys="IPAddress.node_id")
    cloud_resources: Mapped[List["CloudResource"]] = relationship(back_populates="node")
    status_history: Mapped[List["NodeStatusHistory"]] = relationship(back_populates="node", cascade="all, delete-orphan")
    security_events: Mapped[List["SecurityEvent"]] = relationship(back_populates="node")

    __table_args__ = (
        Index("ix_network_nodes_type_status", "node_type", "status"),
        Index("ix_network_nodes_labels", "labels", postgresql_using="gin"),
    )


class NetworkConnection(Base):
    __tablename__ = "network_connections"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    source_node_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("network_nodes.id", ondelete="CASCADE"), nullable=False)
    target_node_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("network_nodes.id", ondelete="CASCADE"), nullable=False)
    source_interface: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    target_interface: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    connection_type: Mapped[ConnectionTypeEnum] = mapped_column(ValueEnum(ConnectionTypeEnum), nullable=False)
    bandwidth_mbps: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    latency_ms: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    status: Mapped[ConnectionStatusEnum] = mapped_column(ValueEnum(ConnectionStatusEnum), default=ConnectionStatusEnum.UP, nullable=False)
    metadata_: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc), nullable=False
    )

    # Relationships
    source_node: Mapped["NetworkNode"] = relationship(back_populates="source_connections", foreign_keys=[source_node_id])
    target_node: Mapped["NetworkNode"] = relationship(back_populates="target_connections", foreign_keys=[target_node_id])

    __table_args__ = (
        Index("ix_network_connections_source", "source_node_id"),
        Index("ix_network_connections_target", "target_node_id"),
        Index("ix_network_connections_status", "status"),
        # Prevent duplicate connections
        UniqueConstraint("source_node_id", "target_node_id", "source_interface", "target_interface", name="uq_connection_unique"),
    )


class NodeStatusHistory(Base):
    __tablename__ = "node_status_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    node_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("network_nodes.id", ondelete="CASCADE"), nullable=False)
    status: Mapped[NodeStatusEnum] = mapped_column(ValueEnum(NodeStatusEnum), nullable=False)
    checked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
    response_time_ms: Mapped[Optional[float]] = mapped_column(Integer, nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Relationships
    node: Mapped["NetworkNode"] = relationship(back_populates="status_history")

    __table_args__ = (
        Index("ix_node_status_history_node_time", "node_id", "checked_at", postgresql_ops={"checked_at": "DESC"}),
        Index("ix_node_status_history_status", "status"),
    )


# ============================================================================
# IP ADDRESS MANAGEMENT (IPAM)
# ============================================================================

class IPNetwork(Base):
    __tablename__ = "ip_networks"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    cidr: Mapped[str] = mapped_column(CIDR, nullable=False)  # GiST index in __table_args__
    version: Mapped[int] = mapped_column(Integer, nullable=False)  # 4 or 6
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    vlan_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    vrf_name: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    tenant_id: Mapped[Optional[UUID]] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    created_by: Mapped[Optional[UUID]] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc), nullable=False
    )

    # Relationships
    created_by_user: Mapped[Optional["User"]] = relationship(back_populates="created_networks", foreign_keys=[created_by])
    subnets: Mapped[List["Subnet"]] = relationship(back_populates="network", cascade="all, delete-orphan")

    __table_args__ = (
        Index("ix_ip_networks_cidr", "cidr", postgresql_using="gist", postgresql_ops={"cidr": "inet_ops"}),
        Index("ix_ip_networks_version", "version"),
    )


class Subnet(Base):
    __tablename__ = "subnets"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    network_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("ip_networks.id", ondelete="CASCADE"), nullable=False)
    parent_subnet_id: Mapped[Optional[UUID]] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("subnets.id", ondelete="SET NULL"), nullable=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    cidr: Mapped[str] = mapped_column(CIDR, nullable=False)  # indexed explicitly in __table_args__
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    gateway_ip: Mapped[Optional[str]] = mapped_column(INET, nullable=True)
    broadcast_ip: Mapped[Optional[str]] = mapped_column(INET, nullable=True)
    vlan_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    vrf_name: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    purpose: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_reserved: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_by: Mapped[Optional[UUID]] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc), nullable=False
    )

    # Relationships
    network: Mapped["IPNetwork"] = relationship(back_populates="subnets")
    parent_subnet: Mapped[Optional["Subnet"]] = relationship(remote_side=[id], back_populates="child_subnets")
    child_subnets: Mapped[List["Subnet"]] = relationship(back_populates="parent_subnet")
    created_by_user: Mapped[Optional["User"]] = relationship(back_populates="created_subnets", foreign_keys=[created_by])
    ip_addresses: Mapped[List["IPAddress"]] = relationship(back_populates="subnet", cascade="all, delete-orphan")
    ip_reservations: Mapped[List["IPReservation"]] = relationship(back_populates="subnet", cascade="all, delete-orphan")

    __table_args__ = (
        Index("ix_subnets_network_id", "network_id"),
        Index("ix_subnets_parent_subnet_id", "parent_subnet_id"),
        Index("ix_subnets_cidr", "cidr", postgresql_using="gist", postgresql_ops={"cidr": "inet_ops"}),
        Index("ix_subnets_purpose", "purpose"),
    )


class IPAddress(Base):
    __tablename__ = "ip_addresses"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    subnet_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("subnets.id", ondelete="CASCADE"), nullable=False)
    ip_address: Mapped[str] = mapped_column(INET, nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[IPStatusEnum] = mapped_column(ValueEnum(IPStatusEnum), default=IPStatusEnum.AVAILABLE, nullable=False)  # indexed explicitly in __table_args__
    allocation_type: Mapped[Optional[AllocationTypeEnum]] = mapped_column(ValueEnum(AllocationTypeEnum), nullable=True)
    hostname: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    mac_address: Mapped[Optional[str]] = mapped_column(MACADDR, nullable=True, index=True)
    node_id: Mapped[Optional[UUID]] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("network_nodes.id", ondelete="SET NULL"), nullable=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    allocated_by: Mapped[Optional[UUID]] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    allocated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc), nullable=False
    )

    # Relationships
    subnet: Mapped["Subnet"] = relationship(back_populates="ip_addresses")
    node: Mapped[Optional["NetworkNode"]] = relationship(back_populates="ip_addresses", foreign_keys=[node_id])
    allocated_by_user: Mapped[Optional["User"]] = relationship(back_populates="allocated_ips", foreign_keys=[allocated_by])

    __table_args__ = (
        Index("ix_ip_addresses_subnet_id", "subnet_id"),
        Index("ix_ip_addresses_ip", "ip_address"),
        Index("ix_ip_addresses_status", "status"),
        Index("ix_ip_addresses_node_id", "node_id"),
        Index("ix_ip_addresses_mac", "mac_address"),
        UniqueConstraint("subnet_id", "ip_address", name="uq_ip_address_unique"),
    )


class IPReservation(Base):
    __tablename__ = "ip_reservations"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    subnet_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("subnets.id", ondelete="CASCADE"), nullable=False)
    ip_address: Mapped[str] = mapped_column(INET, nullable=False, index=True)
    mac_address: Mapped[Optional[str]] = mapped_column(MACADDR, nullable=True)
    hostname: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    reserved_by: Mapped[Optional[UUID]] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    reserved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    # Relationships
    subnet: Mapped["Subnet"] = relationship(back_populates="ip_reservations")

    __table_args__ = (
        Index("ix_ip_reservations_subnet_id", "subnet_id"),
        Index("ix_ip_reservations_expires_at", "expires_at", postgresql_where=text("expires_at IS NOT NULL")),
        UniqueConstraint("subnet_id", "ip_address", name="uq_ip_reservation_unique"),
    )


# ============================================================================
# MONITORING & METRICS
# ============================================================================

class MetricDefinition(Base):
    __tablename__ = "metric_definitions"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    display_name: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    unit: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    metric_type: Mapped[str] = mapped_column(String(20), nullable=False)  # gauge, counter, histogram, summary
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    retention_days: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )


class DeviceMetric(Base):
    __tablename__ = "device_metrics"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    node_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("network_nodes.id", ondelete="CASCADE"), nullable=False)
    metric_definition_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("metric_definitions.id", ondelete="CASCADE"), nullable=False)
    value: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    labels: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    __table_args__ = (
        Index("ix_device_metrics_node_time", "node_id", "recorded_at", postgresql_ops={"recorded_at": "DESC"}),
        Index("ix_device_metrics_def_time", "metric_definition_id", "recorded_at", postgresql_ops={"recorded_at": "DESC"}),
        Index("ix_device_metrics_labels", "labels", postgresql_using="gin"),
    )


class AlertRule(Base):
    __tablename__ = "alert_rules"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    metric_name: Mapped[str] = mapped_column(String(100), nullable=False)
    condition: Mapped[AlertConditionEnum] = mapped_column(ValueEnum(AlertConditionEnum), nullable=False)
    threshold: Mapped[float] = mapped_column(Float, nullable=False)
    duration_seconds: Mapped[int] = mapped_column(Integer, default=60, nullable=False)
    severity: Mapped[AlertSeverityEnum] = mapped_column(ValueEnum(AlertSeverityEnum), default=AlertSeverityEnum.WARNING, nullable=False)
    labels: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    annotations: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_by: Mapped[Optional[UUID]] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc), nullable=False
    )

    # Relationships
    created_by_user: Mapped[Optional["User"]] = relationship(back_populates="created_alert_rules", foreign_keys=[created_by])
    alerts: Mapped[List["Alert"]] = relationship(back_populates="rule", cascade="all, delete-orphan")

    __table_args__ = (
        Index("ix_alert_rules_enabled", "is_enabled", postgresql_where=text("is_enabled = TRUE")),
    )


class Alert(Base):
    __tablename__ = "alerts"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    rule_id: Mapped[Optional[UUID]] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("alert_rules.id", ondelete="SET NULL"), nullable=True)
    node_id: Mapped[Optional[UUID]] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("network_nodes.id", ondelete="SET NULL"), nullable=True)
    metric_name: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    current_value: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    threshold: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    severity: Mapped[AlertSeverityEnum] = mapped_column(ValueEnum(AlertSeverityEnum), nullable=False)
    status: Mapped[AlertStatusEnum] = mapped_column(ValueEnum(AlertStatusEnum), default=AlertStatusEnum.FIRING, nullable=False)
    labels: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    annotations: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    starts_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
    acknowledged_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    acknowledged_by: Mapped[Optional[UUID]] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    # Relationships
    rule: Mapped[Optional["AlertRule"]] = relationship(back_populates="alerts")
    node: Mapped[Optional["NetworkNode"]] = relationship()
    acknowledged_by_user: Mapped[Optional["User"]] = relationship(back_populates="acknowledged_alerts", foreign_keys=[acknowledged_by])

    __table_args__ = (
        Index("ix_alerts_status_time", "status", "starts_at", postgresql_ops={"starts_at": "DESC"}),
        Index("ix_alerts_node_time", "node_id", "starts_at", postgresql_ops={"starts_at": "DESC"}),
        Index("ix_alerts_severity", "severity"),
    )


# ============================================================================
# SECURITY
# ============================================================================

class SecurityEvent(Base):
    __tablename__ = "security_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_type: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    source_ip: Mapped[Optional[str]] = mapped_column(INET, nullable=True, index=True)
    destination_ip: Mapped[Optional[str]] = mapped_column(INET, nullable=True, index=True)
    source_port: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    destination_port: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    protocol: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    severity: Mapped[SecurityEventSeverityEnum] = mapped_column(ValueEnum(SecurityEventSeverityEnum), default=SecurityEventSeverityEnum.MEDIUM, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, default=50.0, nullable=False)
    detection_method: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    rule_id: Mapped[Optional[UUID]] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    raw_log: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    enriched_data: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    node_id: Mapped[Optional[UUID]] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("network_nodes.id", ondelete="SET NULL"), nullable=True)
    detected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    # Relationships
    node: Mapped[Optional["NetworkNode"]] = relationship(back_populates="security_events")

    __table_args__ = (
        Index("ix_security_events_type_time", "event_type", "detected_at", postgresql_ops={"detected_at": "DESC"}),
        Index("ix_security_events_source_ip_time", "source_ip", "detected_at", postgresql_ops={"detected_at": "DESC"}),
        Index("ix_security_events_severity_time", "severity", "detected_at", postgresql_ops={"detected_at": "DESC"}),
        Index("ix_security_events_node_time", "node_id", "detected_at", postgresql_ops={"detected_at": "DESC"}),
    )


class DetectionRule(Base):
    __tablename__ = "detection_rules"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    rule_type: Mapped[DetectionRuleTypeEnum] = mapped_column(ValueEnum(DetectionRuleTypeEnum), nullable=False)
    query: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[SecurityEventSeverityEnum] = mapped_column(ValueEnum(SecurityEventSeverityEnum), default=SecurityEventSeverityEnum.MEDIUM, nullable=False)
    mitre_technique: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_by: Mapped[Optional[UUID]] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc), nullable=False
    )

    __table_args__ = (
        Index("ix_detection_rules_enabled", "is_enabled", postgresql_where=text("is_enabled = TRUE")),
    )


class SecurityAlert(Base):
    __tablename__ = "security_alerts"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    severity: Mapped[SecurityEventSeverityEnum] = mapped_column(ValueEnum(SecurityEventSeverityEnum), nullable=False)
    status: Mapped[SecurityAlertStatusEnum] = mapped_column(ValueEnum(SecurityAlertStatusEnum), default=SecurityAlertStatusEnum.OPEN, nullable=False)
    source_events: Mapped[List[int]] = mapped_column(ARRAY(Integer), default=list, nullable=False)
    affected_nodes: Mapped[List[UUID]] = mapped_column(ARRAY(PG_UUID(as_uuid=True)), default=list, nullable=False)
    mitre_tactics: Mapped[List[str]] = mapped_column(ARRAY(String), default=list, nullable=False)
    mitre_techniques: Mapped[List[str]] = mapped_column(ARRAY(String), default=list, nullable=False)
    assigned_to: Mapped[Optional[UUID]] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc), nullable=False
    )
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_by: Mapped[Optional[UUID]] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)

    __table_args__ = (
        Index("ix_security_alerts_status_time", "status", "created_at", postgresql_ops={"created_at": "DESC"}),
        Index("ix_security_alerts_severity_time", "severity", "created_at", postgresql_ops={"created_at": "DESC"}),
        Index("ix_security_alerts_assigned", "assigned_to"),
    )


# ============================================================================
# TROUBLESHOOTING & DIAGNOSTICS
# ============================================================================

class DiagnosticCheck(Base):
    __tablename__ = "diagnostic_checks"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    display_name: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    category: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    check_type: Mapped[DiagnosticCheckTypeEnum] = mapped_column(ValueEnum(DiagnosticCheckTypeEnum), nullable=False)
    parameters: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    timeout_seconds: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    __table_args__ = (
        Index("ix_diagnostic_checks_category", "category"),
        Index("ix_diagnostic_checks_enabled", "is_enabled", postgresql_where=text("is_enabled = TRUE")),
    )


class DiagnosticRun(Base):
    __tablename__ = "diagnostic_runs"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    source_node_id: Mapped[Optional[UUID]] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("network_nodes.id"), nullable=True)
    target_node_id: Mapped[Optional[UUID]] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("network_nodes.id"), nullable=True)
    target_ip: Mapped[Optional[str]] = mapped_column(INET, nullable=True)
    target_port: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    check_ids: Mapped[List[UUID]] = mapped_column(ARRAY(PG_UUID(as_uuid=True)), default=list, nullable=False)
    status: Mapped[DiagnosticRunStatusEnum] = mapped_column(ValueEnum(DiagnosticRunStatusEnum), default=DiagnosticRunStatusEnum.PENDING, nullable=False)
    initiated_by: Mapped[Optional[UUID]] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    # Relationships
    source_node: Mapped[Optional["NetworkNode"]] = relationship(foreign_keys=[source_node_id])
    target_node: Mapped[Optional["NetworkNode"]] = relationship(foreign_keys=[target_node_id])
    initiated_by_user: Mapped[Optional["User"]] = relationship(back_populates="initiated_diagnostics", foreign_keys=[initiated_by])
    results: Mapped[List["DiagnosticResult"]] = relationship(back_populates="run", cascade="all, delete-orphan")
    report: Mapped[Optional["DiagnosticReport"]] = relationship(back_populates="run", cascade="all, delete-orphan")

    __table_args__ = (
        Index("ix_diagnostic_runs_status", "status"),
        Index("ix_diagnostic_runs_initiated", "initiated_by"),
        Index("ix_diagnostic_runs_time", "created_at", postgresql_ops={"created_at": "DESC"}),
    )


class DiagnosticResult(Base):
    __tablename__ = "diagnostic_results"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    run_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("diagnostic_runs.id", ondelete="CASCADE"), nullable=False)
    check_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("diagnostic_checks.id", ondelete="CASCADE"), nullable=False)
    status: Mapped[Optional[DiagnosticResultStatusEnum]] = mapped_column(ValueEnum(DiagnosticResultStatusEnum), nullable=True)
    output: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    evidence: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    duration_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    executed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    # Relationships
    run: Mapped["DiagnosticRun"] = relationship(back_populates="results")
    check: Mapped["DiagnosticCheck"] = relationship()

    __table_args__ = (
        Index("ix_diagnostic_results_run", "run_id"),
        Index("ix_diagnostic_results_check", "check_id"),
    )


class DiagnosticReport(Base):
    __tablename__ = "diagnostic_reports"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    run_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("diagnostic_runs.id", ondelete="CASCADE"), nullable=False)
    problem_summary: Mapped[str] = mapped_column(Text, nullable=False)
    root_cause: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    evidence: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    affected_nodes: Mapped[List[UUID]] = mapped_column(ARRAY(PG_UUID(as_uuid=True)), default=list, nullable=False)
    severity: Mapped[Optional[DiagnosticSeverityEnum]] = mapped_column(ValueEnum(DiagnosticSeverityEnum), nullable=True)
    recommended_solution: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    confidence_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    generated_by: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)  # auto, ai_assistant, manual
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    # Relationships
    run: Mapped["DiagnosticRun"] = relationship(back_populates="report")

    __table_args__ = (
        Index("ix_diagnostic_reports_run", "run_id"),
        Index("ix_diagnostic_reports_severity", "severity"),
    )


# ============================================================================
# AI ASSISTANT
# ============================================================================

class AIConversation(Base):
    __tablename__ = "ai_conversations"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    title: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)
    model: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    system_prompt: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    context_window_size: Mapped[int] = mapped_column(Integer, default=8192, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc), nullable=False
    )

    # Relationships
    user: Mapped["User"] = relationship(back_populates="ai_conversations")
    messages: Mapped[List["AIMessage"]] = relationship(back_populates="conversation", cascade="all, delete-orphan", order_by="AIMessage.created_at")

    __table_args__ = (
        Index("ix_ai_conversations_user", "user_id"),
        Index("ix_ai_conversations_updated", "updated_at", postgresql_ops={"updated_at": "DESC"}),
    )


class AIMessage(Base):
    __tablename__ = "ai_messages"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    conversation_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("ai_conversations.id", ondelete="CASCADE"), nullable=False)
    role: Mapped[AIMessageRoleEnum] = mapped_column(ValueEnum(AIMessageRoleEnum), nullable=False)
    content: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    tool_calls: Mapped[List[dict]] = mapped_column(ARRAY(JSONB), default=list, nullable=False)
    tool_results: Mapped[List[dict]] = mapped_column(ARRAY(JSONB), default=list, nullable=False)
    tokens_used: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    model: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    # Relationships
    conversation: Mapped["AIConversation"] = relationship(back_populates="messages")

    __table_args__ = (
        Index("ix_ai_messages_conv_time", "conversation_id", "created_at"),
    )


class AIPendingAction(Base):
    """A state-changing tool call proposed by the AI (chat or MCP) that waits for a
    human with the matching permission to approve or reject it."""
    __tablename__ = "ai_pending_actions"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    conversation_id: Mapped[Optional[UUID]] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("ai_conversations.id", ondelete="CASCADE"), nullable=True
    )
    requested_by: Mapped[Optional[UUID]] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    source: Mapped[str] = mapped_column(String(20), default="chat", nullable=False)  # chat | mcp
    tool_name: Mapped[str] = mapped_column(String(100), nullable=False)
    arguments: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    # pending | approved | rejected | failed | expired
    status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)
    result: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    resolved_by: Mapped[Optional[UUID]] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_ai_pending_actions_status", "status", "created_at"),
        Index("ix_ai_pending_actions_conversation", "conversation_id"),
    )


class AITool(Base):
    __tablename__ = "ai_tools"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    parameters_schema: Mapped[dict] = mapped_column(JSONB, nullable=False)
    return_schema: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    is_destructive: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    requires_approval: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    category: Mapped[AIToolCategoryEnum] = mapped_column(ValueEnum(AIToolCategoryEnum), nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    __table_args__ = (
        Index("ix_ai_tools_category", "category"),
        Index("ix_ai_tools_enabled", "is_enabled", postgresql_where=text("is_enabled = TRUE")),
    )


# ============================================================================
# AUTOMATION
# ============================================================================

class AutomationJob(Base):
    __tablename__ = "automation_jobs"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    job_type: Mapped[AutomationJobTypeEnum] = mapped_column(ValueEnum(AutomationJobTypeEnum), nullable=False)
    schedule_cron: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    parameters: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    target_nodes: Mapped[List[UUID]] = mapped_column(ARRAY(PG_UUID(as_uuid=True)), default=list, nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    requires_approval: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    dry_run_by_default: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_by: Mapped[Optional[UUID]] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc), nullable=False
    )

    # Relationships
    created_by_user: Mapped[Optional["User"]] = relationship(back_populates="created_automation_jobs", foreign_keys=[created_by])
    runs: Mapped[List["AutomationRun"]] = relationship(back_populates="job", cascade="all, delete-orphan")

    __table_args__ = (
        Index("ix_automation_jobs_enabled", "is_enabled", postgresql_where=text("is_enabled = TRUE")),
        Index("ix_automation_jobs_schedule", "schedule_cron", postgresql_where=text("schedule_cron IS NOT NULL")),
    )


class AutomationRun(Base):
    __tablename__ = "automation_runs"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    job_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("automation_jobs.id", ondelete="CASCADE"), nullable=False)
    status: Mapped[AutomationRunStatusEnum] = mapped_column(ValueEnum(AutomationRunStatusEnum), default=AutomationRunStatusEnum.PENDING, nullable=False)
    trigger_type: Mapped[AutomationTriggerTypeEnum] = mapped_column(ValueEnum(AutomationTriggerTypeEnum), nullable=False)
    parameters: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    dry_run: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    approval_requested_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    approved_by: Mapped[Optional[UUID]] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    result_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    # Relationships
    job: Mapped["AutomationJob"] = relationship(back_populates="runs")
    approved_by_user: Mapped[Optional["User"]] = relationship(back_populates="approved_automation_runs", foreign_keys=[approved_by])
    approval_requests: Mapped[List["ApprovalRequest"]] = relationship(back_populates="run", cascade="all, delete-orphan")

    __table_args__ = (
        Index("ix_automation_runs_job", "job_id"),
        Index("ix_automation_runs_status", "status"),
        Index("ix_automation_runs_time", "created_at", postgresql_ops={"created_at": "DESC"}),
    )


class ApprovalRequest(Base):
    __tablename__ = "approval_requests"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    run_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("automation_runs.id", ondelete="CASCADE"), nullable=False)
    requested_by: Mapped[Optional[UUID]] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    approvers: Mapped[List[UUID]] = mapped_column(ARRAY(PG_UUID(as_uuid=True)), default=list, nullable=False)
    approval_type: Mapped[ApprovalTypeEnum] = mapped_column(ValueEnum(ApprovalTypeEnum), nullable=False)
    status: Mapped[ApprovalStatusEnum] = mapped_column(ValueEnum(ApprovalStatusEnum), default=ApprovalStatusEnum.PENDING, nullable=False)
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    # Relationships
    run: Mapped["AutomationRun"] = relationship(back_populates="approval_requests")

    __table_args__ = (
        Index("ix_approval_requests_run", "run_id"),
        Index("ix_approval_requests_status", "status"),
    )


# ============================================================================
# AUDIT & CLOUD INTEGRATION
# ============================================================================

class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[Optional[UUID]] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    resource_type: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    resource_id: Mapped[Optional[UUID]] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    old_values: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    new_values: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    ip_address: Mapped[Optional[str]] = mapped_column(INET, nullable=True)
    user_agent: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    request_id: Mapped[Optional[UUID]] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    status: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    # Relationships
    user: Mapped[Optional["User"]] = relationship(back_populates="audit_logs")

    __table_args__ = (
        Index("ix_audit_logs_user_time", "user_id", "created_at", postgresql_ops={"created_at": "DESC"}),
        Index("ix_audit_logs_resource_time", "resource_type", "resource_id", "created_at", postgresql_ops={"created_at": "DESC"}),
        Index("ix_audit_logs_action_time", "action", "created_at", postgresql_ops={"created_at": "DESC"}),
        Index("ix_audit_logs_request", "request_id"),
    )


class CloudProvider(Base):
    __tablename__ = "cloud_providers"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    provider_type: Mapped[CloudProviderTypeEnum] = mapped_column(ValueEnum(CloudProviderTypeEnum), nullable=False)
    region: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    credentials_ref: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    config: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    created_by: Mapped[Optional[UUID]] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc), nullable=False
    )

    # Relationships
    created_by_user: Mapped[Optional["User"]] = relationship(back_populates="created_cloud_providers", foreign_keys=[created_by])
    resources: Mapped[List["CloudResource"]] = relationship(back_populates="provider", cascade="all, delete-orphan")

    __table_args__ = (
        Index("ix_cloud_providers_type", "provider_type"),
        Index("ix_cloud_providers_active", "is_active", postgresql_where=text("is_active = TRUE")),
    )


class CloudResource(Base):
    __tablename__ = "cloud_resources"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    provider_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("cloud_providers.id", ondelete="CASCADE"), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(100), nullable=False)
    resource_id: Mapped[str] = mapped_column(String(200), nullable=False)
    name: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    region: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    properties: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    tags: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    node_id: Mapped[Optional[UUID]] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("network_nodes.id", ondelete="SET NULL"), nullable=True)
    last_synced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    # Relationships
    provider: Mapped["CloudProvider"] = relationship(back_populates="resources")
    node: Mapped[Optional["NetworkNode"]] = relationship(back_populates="cloud_resources")

    __table_args__ = (
        Index("ix_cloud_resources_provider", "provider_id"),
        Index("ix_cloud_resources_type", "resource_type"),
        Index("ix_cloud_resources_node", "node_id"),
        UniqueConstraint("provider_id", "resource_type", "resource_id", name="uq_cloud_resource_unique"),
    )


# ============================================================================
# SIMULATION LAB
# ============================================================================

class SimulationTopology(Base):
    __tablename__ = "simulation_topologies"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    engine: Mapped[SimulationEngineEnum] = mapped_column(
        ValueEnum(SimulationEngineEnum), default=SimulationEngineEnum.DOCKER, nullable=False
    )
    status: Mapped[SimulationStatusEnum] = mapped_column(
        ValueEnum(SimulationStatusEnum), default=SimulationStatusEnum.DEFINED, nullable=False
    )
    topology_definition: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    deploy_details: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_by: Mapped[Optional[UUID]] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    deployed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    impairments: Mapped[List["NetworkImpairment"]] = relationship(
        back_populates="topology", cascade="all, delete-orphan"
    )

    __table_args__ = (
        Index("ix_simulation_topologies_status", "status"),
        Index("ix_simulation_topologies_created_by", "created_by"),
    )


class NetworkImpairment(Base):
    __tablename__ = "network_impairments"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    topology_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("simulation_topologies.id", ondelete="CASCADE"), nullable=False
    )
    type: Mapped[ImpairmentTypeEnum] = mapped_column(ValueEnum(ImpairmentTypeEnum), nullable=False)
    target: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    parameters: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
    removed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    topology: Mapped["SimulationTopology"] = relationship(back_populates="impairments")

    __table_args__ = (
        Index("ix_network_impairments_topology", "topology_id"),
        Index("ix_network_impairments_active", "topology_id", "active"),
    )


class ConfigSnapshot(Base):
    __tablename__ = "config_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    node_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("network_nodes.id", ondelete="CASCADE"), nullable=False)
    taken_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    content_encrypted: Mapped[str] = mapped_column(Text, nullable=False)  # Fernet; configs contain secrets

    __table_args__ = (Index("ix_config_snapshots_node_time", "node_id", "taken_at"),)


class SyslogEvent(Base):
    __tablename__ = "syslog_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    source_ip: Mapped[str] = mapped_column(INET, nullable=False)
    node_id: Mapped[Optional[UUID]] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("network_nodes.id", ondelete="SET NULL"), nullable=True)
    facility: Mapped[int] = mapped_column(Integer, nullable=False)
    severity: Mapped[int] = mapped_column(Integer, nullable=False)  # 0 emergency .. 7 debug
    hostname: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    app_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    message: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        Index("ix_syslog_events_received", "received_at"),
        Index("ix_syslog_events_node_time", "node_id", "received_at"),
        Index("ix_syslog_events_source", "source_ip"),
    )


# Foreign keys that are filtered/joined on but had no index (P0-11).
# Kept as a list so the migration and a regression test can reference the same set.
UNINDEXED_FOREIGN_KEYS = [
    ("alert_rules", "created_by"),
    ("automation_jobs", "created_by"),
    ("cloud_providers", "created_by"),
    ("detection_rules", "created_by"),
    ("ip_networks", "created_by"),
    ("network_nodes", "created_by"),
    ("security_alerts", "resolved_by"),
    ("user_roles", "role_id"),
    ("user_roles", "assigned_by"),
    ("ai_pending_actions", "requested_by"),
    ("ai_pending_actions", "resolved_by"),
    ("alerts", "rule_id"),
    ("alerts", "acknowledged_by"),
    ("automation_runs", "approved_by"),
    ("diagnostic_runs", "target_node_id"),
    ("diagnostic_runs", "source_node_id"),
    ("subnets", "created_by"),
    ("approval_requests", "requested_by"),
    ("ip_addresses", "allocated_by"),
    ("ip_reservations", "reserved_by"),
]
for _table, _column in UNINDEXED_FOREIGN_KEYS:
    Index(f"ix_{_table}_{_column}", Base.metadata.tables[_table].c[_column])
