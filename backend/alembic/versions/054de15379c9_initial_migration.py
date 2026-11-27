"""Initial migration

Revision ID: 054de15379c9
Revises: 
Create Date: 2026-11-22 09:45:19.921790

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '054de15379c9'
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Create enum types first
    op.execute("CREATE TYPE nodetypeenum AS ENUM ('router', 'switch', 'server', 'vm', 'container', 'vpc', 'subnet', 'gateway', 'firewall', 'cloud_resource')")
    op.execute("CREATE TYPE nodestatusenum AS ENUM ('online', 'offline', 'degraded', 'maintenance', 'unknown')")
    op.execute("CREATE TYPE connectiontypeenum AS ENUM ('ethernet', 'fiber', 'wireless', 'vpn', 'tunnel', 'logical')")
    op.execute("CREATE TYPE connectionstatusenum AS ENUM ('up', 'down', 'degraded')")
    op.execute("CREATE TYPE ipstatusenum AS ENUM ('available', 'allocated', 'reserved', 'conflict')")
    op.execute("CREATE TYPE allocationtypeenum AS ENUM ('static', 'dhcp', 'slaac', 'reserved')")
    op.execute("CREATE TYPE alertseverityenum AS ENUM ('info', 'warning', 'critical')")
    op.execute("CREATE TYPE alertstatusenum AS ENUM ('firing', 'acknowledged', 'resolved')")
    op.execute("CREATE TYPE alertconditionenum AS ENUM ('gt', 'lt', 'gte', 'lte', 'eq', 'neq')")
    op.execute("CREATE TYPE securityeventseverityenum AS ENUM ('low', 'medium', 'high', 'critical')")
    op.execute("CREATE TYPE securityalertstatusenum AS ENUM ('open', 'investigating', 'acknowledged', 'resolved', 'false_positive')")
    op.execute("CREATE TYPE detectionruletypeenum AS ENUM ('threshold', 'pattern', 'behavioral', 'ml')")
    op.execute("CREATE TYPE diagnosticchecktypeenum AS ENUM ('ping', 'traceroute', 'dns_lookup', 'port_check', 'snmp', 'api')")
    op.execute("CREATE TYPE diagnosticrunstatusenum AS ENUM ('pending', 'running', 'completed', 'failed')")
    op.execute("CREATE TYPE diagnosticresultstatusenum AS ENUM ('pass', 'fail', 'warning', 'skipped')")
    op.execute("CREATE TYPE diagnosticseverityenum AS ENUM ('low', 'medium', 'high', 'critical')")
    op.execute("CREATE TYPE aimessageroleenum AS ENUM ('user', 'assistant', 'tool')")
    op.execute("CREATE TYPE aitoolcategoryenum AS ENUM ('topology', 'ipam', 'monitoring', 'security', 'diagnostics', 'cloud', 'automation')")
    op.execute("CREATE TYPE automationjobtypeenum AS ENUM ('diagnostic', 'validation', 'alert_generation', 'connectivity_test', 'report_generation')")
    op.execute("CREATE TYPE automationrunstatusenum AS ENUM ('pending', 'waiting_approval', 'running', 'completed', 'failed', 'cancelled')")
    op.execute("CREATE TYPE automationtriggertypeenum AS ENUM ('manual', 'scheduled', 'event_driven')")
    op.execute("CREATE TYPE approvalstatusenum AS ENUM ('pending', 'approved', 'rejected', 'expired')")
    op.execute("CREATE TYPE approvaltypeenum AS ENUM ('any', 'all', 'majority')")
    op.execute("CREATE TYPE simulationengineenum AS ENUM ('docker', 'mininet')")
    op.execute("CREATE TYPE simulationstatusenum AS ENUM ('defined', 'deploying', 'running', 'stopped', 'error')")
    op.execute("CREATE TYPE impairmenttypeenum AS ENUM ('latency', 'packet_loss', 'bandwidth_limit', 'partition')")
    op.execute("CREATE TYPE cloudprovidertypeenum AS ENUM ('aws', 'azure', 'gcp', 'simulated')")

    # users
    op.create_table(
        'users',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('email', sa.String(length=255), nullable=False),
        sa.Column('username', sa.String(length=100), nullable=False),
        sa.Column('password_hash', sa.String(length=255), nullable=False),
        sa.Column('full_name', sa.String(length=200), nullable=True),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.text('true')),
        sa.Column('is_superuser', sa.Boolean(), nullable=False, server_default=sa.text('false')),
        sa.Column('mfa_enabled', sa.Boolean(), nullable=False, server_default=sa.text('false')),
        sa.Column('mfa_secret', sa.String(length=32), nullable=True),
        sa.Column('last_login', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('email'),
        sa.UniqueConstraint('username'),
    )
    op.create_index('ix_users_email', 'users', ['email'], unique=True)
    op.create_index('ix_users_username', 'users', ['username'], unique=True)

    # roles
    op.create_table(
        'roles',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('name', sa.String(length=50), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('permissions', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('name'),
    )

    # user_roles
    op.create_table(
        'user_roles',
        sa.Column('user_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('role_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('assigned_by', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('assigned_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['assigned_by'], ['users.id'], ),
        sa.ForeignKeyConstraint(['role_id'], ['roles.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('user_id', 'role_id'),
    )

    # api_keys
    op.create_table(
        'api_keys',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('name', sa.String(length=100), nullable=False),
        sa.Column('key_hash', sa.String(length=255), nullable=False),
        sa.Column('key_prefix', sa.String(length=20), nullable=False),
        sa.Column('user_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('scopes', postgresql.ARRAY(sa.String()), nullable=False, server_default=sa.text("'{}'::varchar[]")),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('last_used_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_api_keys_user_id', 'api_keys', ['user_id'])
    op.create_index('ix_api_keys_key_prefix', 'api_keys', ['key_prefix'])

    # sessions
    op.create_table(
        'sessions',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('user_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('refresh_token_hash', sa.String(length=255), nullable=False),
        sa.Column('user_agent', sa.Text(), nullable=True),
        sa.Column('ip_address', postgresql.INET(), nullable=True),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('revoked_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_sessions_user_id', 'sessions', ['user_id'])
    op.create_index('ix_sessions_expires_at', 'sessions', ['expires_at'], postgresql_where=sa.text('revoked_at IS NULL'))

    # network_nodes
    op.create_table(
        'network_nodes',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('name', sa.String(length=200), nullable=False),
        sa.Column('node_type', postgresql.ENUM('router', 'switch', 'server', 'vm', 'container', 'vpc', 'subnet', 'gateway', 'firewall', 'cloud_resource', name='nodetypeenum', create_type=False), nullable=False),
        sa.Column('vendor', sa.String(length=100), nullable=True),
        sa.Column('model', sa.String(length=100), nullable=True),
        sa.Column('os_version', sa.String(length=100), nullable=True),
        sa.Column('management_ip', postgresql.INET(), nullable=True),
        sa.Column('location', sa.String(length=200), nullable=True),
        sa.Column('rack', sa.String(length=50), nullable=True),
        sa.Column('status', postgresql.ENUM('online', 'offline', 'degraded', 'maintenance', 'unknown', name='nodestatusenum', create_type=False), server_default=sa.text("'unknown'::nodestatusenum"), nullable=False),
        sa.Column('metadata_', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column('labels', postgresql.ARRAY(sa.String()), nullable=False, server_default=sa.text("'{}'::varchar[]")),
        sa.Column('created_by', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['created_by'], ['users.id'], ),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_network_nodes_type_status', 'network_nodes', ['node_type', 'status'])
    op.create_index('ix_network_nodes_labels', 'network_nodes', ['labels'], postgresql_using='gin')
    op.create_index('ix_network_nodes_mgmt_ip', 'network_nodes', ['management_ip'])

    # network_connections
    op.create_table(
        'network_connections',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('source_node_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('target_node_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('source_interface', sa.String(length=100), nullable=True),
        sa.Column('target_interface', sa.String(length=100), nullable=True),
        sa.Column('connection_type', postgresql.ENUM('ethernet', 'fiber', 'wireless', 'vpn', 'tunnel', 'logical', name='connectiontypeenum', create_type=False), nullable=False),
        sa.Column('bandwidth_mbps', sa.Integer(), nullable=True),
        sa.Column('latency_ms', sa.Numeric(precision=10, scale=3), nullable=True),
        sa.Column('status', postgresql.ENUM('up', 'down', 'degraded', name='connectionstatusenum', create_type=False), server_default=sa.text("'up'::connectionstatusenum"), nullable=False),
        sa.Column('metadata_', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint('source_node_id != target_node_id', name='no_self_loop'),
        sa.ForeignKeyConstraint(['source_node_id'], ['network_nodes.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['target_node_id'], ['network_nodes.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('source_node_id', 'target_node_id', 'source_interface', 'target_interface', name='uq_connection_unique'),
    )
    op.create_index('ix_network_connections_source', 'network_connections', ['source_node_id'])
    op.create_index('ix_network_connections_target', 'network_connections', ['target_node_id'])
    op.create_index('ix_network_connections_status', 'network_connections', ['status'])

    # node_status_history
    op.create_table(
        'node_status_history',
        sa.Column('id', sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column('node_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('status', postgresql.ENUM('online', 'offline', 'degraded', 'maintenance', 'unknown', name='nodestatusenum', create_type=False), nullable=False),
        sa.Column('checked_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('response_time_ms', sa.Numeric(precision=10, scale=3), nullable=True),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(['node_id'], ['network_nodes.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_node_status_history_node_time', 'node_status_history', ['node_id', 'checked_at'], postgresql_ops={'checked_at': 'DESC'})
    op.create_index('ix_node_status_history_status', 'node_status_history', ['status'])

    # ip_networks
    op.create_table(
        'ip_networks',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('name', sa.String(length=200), nullable=False),
        sa.Column('cidr', postgresql.CIDR(), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('vlan_id', sa.Integer(), nullable=True),
        sa.Column('vrf_name', sa.String(length=100), nullable=True),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('created_by', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['created_by'], ['users.id'], ),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_ip_networks_cidr', 'ip_networks', ['cidr'], postgresql_using='gist', postgresql_ops={'cidr': 'inet_ops'})
    op.create_index('ix_ip_networks_version', 'ip_networks', ['version'])

    # subnets
    op.create_table(
        'subnets',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('network_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('parent_subnet_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('name', sa.String(length=200), nullable=False),
        sa.Column('cidr', postgresql.CIDR(), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('gateway_ip', postgresql.INET(), nullable=True),
        sa.Column('broadcast_ip', postgresql.INET(), nullable=True),
        sa.Column('vlan_id', sa.Integer(), nullable=True),
        sa.Column('vrf_name', sa.String(length=100), nullable=True),
        sa.Column('purpose', sa.String(length=100), nullable=True),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('is_reserved', sa.Boolean(), server_default=sa.text('false'), nullable=False),
        sa.Column('created_by', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['created_by'], ['users.id'], ),
        sa.ForeignKeyConstraint(['network_id'], ['ip_networks.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['parent_subnet_id'], ['subnets.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_subnets_network_id', 'subnets', ['network_id'])
    op.create_index('ix_subnets_parent_subnet_id', 'subnets', ['parent_subnet_id'])
    op.create_index('ix_subnets_cidr', 'subnets', ['cidr'], postgresql_using='gist', postgresql_ops={'cidr': 'inet_ops'})
    op.create_index('ix_subnets_purpose', 'subnets', ['purpose'])

    # ip_addresses
    op.create_table(
        'ip_addresses',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('subnet_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('ip_address', postgresql.INET(), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('status', postgresql.ENUM('available', 'allocated', 'reserved', 'conflict', name='ipstatusenum', create_type=False), server_default=sa.text("'available'::ipstatusenum"), nullable=False),
        sa.Column('allocation_type', postgresql.ENUM('static', 'dhcp', 'slaac', 'reserved', name='allocationtypeenum', create_type=False), nullable=True),
        sa.Column('hostname', sa.String(length=255), nullable=True),
        sa.Column('mac_address', postgresql.MACADDR(), nullable=True),
        sa.Column('node_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('allocated_by', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('allocated_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['allocated_by'], ['users.id'], ),
        sa.ForeignKeyConstraint(['node_id'], ['network_nodes.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['subnet_id'], ['subnets.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('subnet_id', 'ip_address', name='uq_ip_address_unique'),
    )
    op.create_index('ix_ip_addresses_subnet_id', 'ip_addresses', ['subnet_id'])
    op.create_index('ix_ip_addresses_ip', 'ip_addresses', ['ip_address'])
    op.create_index('ix_ip_addresses_status', 'ip_addresses', ['status'])
    op.create_index('ix_ip_addresses_node_id', 'ip_addresses', ['node_id'])
    op.create_index('ix_ip_addresses_mac', 'ip_addresses', ['mac_address'])

    # ip_reservations
    op.create_table(
        'ip_reservations',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('subnet_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('ip_address', postgresql.INET(), nullable=False),
        sa.Column('mac_address', postgresql.MACADDR(), nullable=True),
        sa.Column('hostname', sa.String(length=255), nullable=True),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('reserved_by', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('reserved_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['reserved_by'], ['users.id'], ),
        sa.ForeignKeyConstraint(['subnet_id'], ['subnets.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('subnet_id', 'ip_address', name='uq_ip_reservation_unique'),
    )
    op.create_index('ix_ip_reservations_subnet_id', 'ip_reservations', ['subnet_id'])
    op.create_index('ix_ip_reservations_expires_at', 'ip_reservations', ['expires_at'], postgresql_where=sa.text('expires_at IS NOT NULL'))

    # metric_definitions
    op.create_table(
        'metric_definitions',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('name', sa.String(length=100), nullable=False),
        sa.Column('display_name', sa.String(length=200), nullable=True),
        sa.Column('unit', sa.String(length=50), nullable=True),
        sa.Column('metric_type', sa.String(length=20), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('retention_days', sa.Integer(), server_default=sa.text('30'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('name'),
    )

    # device_metrics
    op.create_table(
        'device_metrics',
        sa.Column('id', sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column('node_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('metric_definition_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('value', sa.Numeric(precision=20, scale=6), nullable=True),
        sa.Column('labels', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column('recorded_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['metric_definition_id'], ['metric_definitions.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['node_id'], ['network_nodes.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_device_metrics_node_time', 'device_metrics', ['node_id', 'recorded_at'], postgresql_ops={'recorded_at': 'DESC'})
    op.create_index('ix_device_metrics_def_time', 'device_metrics', ['metric_definition_id', 'recorded_at'], postgresql_ops={'recorded_at': 'DESC'})
    op.create_index('ix_device_metrics_labels', 'device_metrics', ['labels'], postgresql_using='gin')

    # alert_rules
    op.create_table(
        'alert_rules',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('name', sa.String(length=200), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('metric_name', sa.String(length=100), nullable=False),
        sa.Column('condition', postgresql.ENUM('gt', 'lt', 'gte', 'lte', 'eq', 'neq', name='alertconditionenum', create_type=False), nullable=False),
        sa.Column('threshold', sa.Numeric(precision=20, scale=6), nullable=False),
        sa.Column('duration_seconds', sa.Integer(), server_default=sa.text('60'), nullable=False),
        sa.Column('severity', postgresql.ENUM('info', 'warning', 'critical', name='alertseverityenum', create_type=False), server_default=sa.text("'warning'::alertseverityenum"), nullable=False),
        sa.Column('labels', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column('annotations', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column('is_enabled', sa.Boolean(), server_default=sa.text('true'), nullable=False),
        sa.Column('created_by', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['created_by'], ['users.id'], ),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_alert_rules_enabled', 'alert_rules', ['is_enabled'], postgresql_where=sa.text('is_enabled = TRUE'))

    # alerts
    op.create_table(
        'alerts',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('rule_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('node_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('metric_name', sa.String(length=100), nullable=True),
        sa.Column('current_value', sa.Numeric(precision=20, scale=6), nullable=True),
        sa.Column('threshold', sa.Numeric(precision=20, scale=6), nullable=True),
        sa.Column('severity', postgresql.ENUM('info', 'warning', 'critical', name='alertseverityenum', create_type=False), nullable=False),
        sa.Column('status', postgresql.ENUM('firing', 'acknowledged', 'resolved', name='alertstatusenum', create_type=False), server_default=sa.text("'firing'::alertstatusenum"), nullable=False),
        sa.Column('labels', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column('annotations', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column('starts_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('acknowledged_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('acknowledged_by', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('resolved_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['acknowledged_by'], ['users.id'], ),
        sa.ForeignKeyConstraint(['node_id'], ['network_nodes.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['rule_id'], ['alert_rules.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_alerts_status_time', 'alerts', ['status', 'starts_at'], postgresql_ops={'starts_at': 'DESC'})
    op.create_index('ix_alerts_node_time', 'alerts', ['node_id', 'starts_at'], postgresql_ops={'starts_at': 'DESC'})
    op.create_index('ix_alerts_severity', 'alerts', ['severity'])

    # security_events
    op.create_table(
        'security_events',
        sa.Column('id', sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column('event_type', sa.String(length=100), nullable=False),
        sa.Column('source_ip', postgresql.INET(), nullable=True),
        sa.Column('destination_ip', postgresql.INET(), nullable=True),
        sa.Column('source_port', sa.Integer(), nullable=True),
        sa.Column('destination_port', sa.Integer(), nullable=True),
        sa.Column('protocol', sa.String(length=20), nullable=True),
        sa.Column('severity', postgresql.ENUM('low', 'medium', 'high', 'critical', name='securityeventseverityenum', create_type=False), server_default=sa.text("'medium'::securityeventseverityenum"), nullable=False),
        sa.Column('confidence', sa.Numeric(precision=5, scale=2), server_default=sa.text('50.0'), nullable=False),
        sa.Column('detection_method', sa.String(length=50), nullable=True),
        sa.Column('rule_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('raw_log', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('enriched_data', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column('node_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('detected_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['node_id'], ['network_nodes.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_security_events_type_time', 'security_events', ['event_type', 'detected_at'], postgresql_ops={'detected_at': 'DESC'})
    op.create_index('ix_security_events_source_ip', 'security_events', ['source_ip'])
    op.create_index('ix_security_events_dest_ip', 'security_events', ['destination_ip'])
    op.create_index('ix_security_events_severity_time', 'security_events', ['severity', 'detected_at'], postgresql_ops={'detected_at': 'DESC'})
    op.create_index('ix_security_events_node_time', 'security_events', ['node_id', 'detected_at'], postgresql_ops={'detected_at': 'DESC'})

    # detection_rules
    op.create_table(
        'detection_rules',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('name', sa.String(length=200), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('rule_type', postgresql.ENUM('threshold', 'pattern', 'behavioral', 'ml', name='detectionruletypeenum', create_type=False), nullable=False),
        sa.Column('query', sa.Text(), nullable=False),
        sa.Column('severity', postgresql.ENUM('low', 'medium', 'high', 'critical', name='securityeventseverityenum', create_type=False), server_default=sa.text("'medium'::securityeventseverityenum"), nullable=False),
        sa.Column('mitre_technique', sa.String(length=50), nullable=True),
        sa.Column('is_enabled', sa.Boolean(), server_default=sa.text('true'), nullable=False),
        sa.Column('created_by', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['created_by'], ['users.id'], ),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_detection_rules_enabled', 'detection_rules', ['is_enabled'], postgresql_where=sa.text('is_enabled = TRUE'))

    # security_alerts
    op.create_table(
        'security_alerts',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('title', sa.String(length=300), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('severity', postgresql.ENUM('low', 'medium', 'high', 'critical', name='securityeventseverityenum', create_type=False), nullable=False),
        sa.Column('status', postgresql.ENUM('open', 'investigating', 'acknowledged', 'resolved', 'false_positive', name='securityalertstatusenum', create_type=False), server_default=sa.text("'open'::securityalertstatusenum"), nullable=False),
        sa.Column('source_events', postgresql.ARRAY(sa.BigInteger()), nullable=False, server_default=sa.text("'{}'::bigint[]")),
        sa.Column('affected_nodes', postgresql.ARRAY(postgresql.UUID(as_uuid=True)), nullable=False, server_default=sa.text("'{}'::uuid[]")),
        sa.Column('mitre_tactics', postgresql.ARRAY(sa.String()), nullable=False, server_default=sa.text("'{}'::varchar[]")),
        sa.Column('mitre_techniques', postgresql.ARRAY(sa.String()), nullable=False, server_default=sa.text("'{}'::varchar[]")),
        sa.Column('assigned_to', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('resolved_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('resolved_by', postgresql.UUID(as_uuid=True), nullable=True),
        sa.ForeignKeyConstraint(['assigned_to'], ['users.id'], ),
        sa.ForeignKeyConstraint(['resolved_by'], ['users.id'], ),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_security_alerts_status_time', 'security_alerts', ['status', 'created_at'], postgresql_ops={'created_at': 'DESC'})
    op.create_index('ix_security_alerts_severity_time', 'security_alerts', ['severity', 'created_at'], postgresql_ops={'created_at': 'DESC'})
    op.create_index('ix_security_alerts_assigned', 'security_alerts', ['assigned_to'])

    # diagnostic_checks
    op.create_table(
        'diagnostic_checks',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('name', sa.String(length=100), nullable=False),
        sa.Column('display_name', sa.String(length=200), nullable=True),
        sa.Column('category', sa.String(length=50), nullable=True),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('check_type', postgresql.ENUM('ping', 'traceroute', 'dns_lookup', 'port_check', 'snmp', 'api', name='diagnosticchecktypeenum', create_type=False), nullable=False),
        sa.Column('parameters', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column('timeout_seconds', sa.Integer(), server_default=sa.text('30'), nullable=False),
        sa.Column('is_enabled', sa.Boolean(), server_default=sa.text('true'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('name'),
    )
    op.create_index('ix_diagnostic_checks_category', 'diagnostic_checks', ['category'])
    op.create_index('ix_diagnostic_checks_enabled', 'diagnostic_checks', ['is_enabled'], postgresql_where=sa.text('is_enabled = TRUE'))

    # diagnostic_runs
    op.create_table(
        'diagnostic_runs',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('name', sa.String(length=200), nullable=True),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('source_node_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('target_node_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('target_ip', postgresql.INET(), nullable=True),
        sa.Column('target_port', sa.Integer(), nullable=True),
        sa.Column('status', postgresql.ENUM('pending', 'running', 'completed', 'failed', name='diagnosticrunstatusenum', create_type=False), server_default=sa.text("'pending'::diagnosticrunstatusenum"), nullable=False),
        sa.Column('initiated_by', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['initiated_by'], ['users.id'], ),
        sa.ForeignKeyConstraint(['source_node_id'], ['network_nodes.id'], ),
        sa.ForeignKeyConstraint(['target_node_id'], ['network_nodes.id'], ),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_diagnostic_runs_status', 'diagnostic_runs', ['status'])
    op.create_index('ix_diagnostic_runs_initiated', 'diagnostic_runs', ['initiated_by'])
    op.create_index('ix_diagnostic_runs_time', 'diagnostic_runs', ['created_at'], postgresql_ops={'created_at': 'DESC'})

    # diagnostic_results
    op.create_table(
        'diagnostic_results',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('run_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('check_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('status', postgresql.ENUM('pass', 'fail', 'warning', 'skipped', name='diagnosticresultstatusenum', create_type=False), nullable=True),
        sa.Column('output', sa.Text(), nullable=True),
        sa.Column('evidence', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column('duration_ms', sa.Integer(), nullable=True),
        sa.Column('executed_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['check_id'], ['diagnostic_checks.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['run_id'], ['diagnostic_runs.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_diagnostic_results_run', 'diagnostic_results', ['run_id'])
    op.create_index('ix_diagnostic_results_check', 'diagnostic_results', ['check_id'])

    # diagnostic_reports
    op.create_table(
        'diagnostic_reports',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('run_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('problem_summary', sa.Text(), nullable=False),
        sa.Column('root_cause', sa.Text(), nullable=True),
        sa.Column('evidence', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column('affected_nodes', postgresql.ARRAY(postgresql.UUID(as_uuid=True)), nullable=False, server_default=sa.text("'{}'::uuid[]")),
        sa.Column('severity', postgresql.ENUM('low', 'medium', 'high', 'critical', name='diagnosticseverityenum', create_type=False), nullable=True),
        sa.Column('recommended_solution', sa.Text(), nullable=True),
        sa.Column('confidence_score', sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column('generated_by', sa.String(length=50), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['run_id'], ['diagnostic_runs.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_diagnostic_reports_run', 'diagnostic_reports', ['run_id'])
    op.create_index('ix_diagnostic_reports_severity', 'diagnostic_reports', ['severity'])

    # ai_conversations
    op.create_table(
        'ai_conversations',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('user_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('title', sa.String(length=300), nullable=True),
        sa.Column('model', sa.String(length=100), nullable=True),
        sa.Column('system_prompt', sa.Text(), nullable=True),
        sa.Column('context_window_size', sa.Integer(), server_default=sa.text('8192'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_ai_conversations_user', 'ai_conversations', ['user_id'])
    op.create_index('ix_ai_conversations_updated', 'ai_conversations', ['updated_at'], postgresql_ops={'updated_at': 'DESC'})

    # ai_messages
    op.create_table(
        'ai_messages',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('conversation_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('role', postgresql.ENUM('user', 'assistant', 'tool', name='aimessageroleenum', create_type=False), nullable=False),
        sa.Column('content', sa.Text(), nullable=True),
        sa.Column('tool_calls', postgresql.ARRAY(postgresql.JSONB(astext_type=sa.Text())), nullable=False, server_default=sa.text("'{}'::jsonb[]")),
        sa.Column('tool_results', postgresql.ARRAY(postgresql.JSONB(astext_type=sa.Text())), nullable=False, server_default=sa.text("'{}'::jsonb[]")),
        sa.Column('tokens_used', sa.Integer(), nullable=True),
        sa.Column('model', sa.String(length=100), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['conversation_id'], ['ai_conversations.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_ai_messages_conv_time', 'ai_messages', ['conversation_id', 'created_at'])

    # ai_tools
    op.create_table(
        'ai_tools',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('name', sa.String(length=100), nullable=False),
        sa.Column('description', sa.Text(), nullable=False),
        sa.Column('parameters_schema', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('return_schema', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('is_destructive', sa.Boolean(), server_default=sa.text('false'), nullable=False),
        sa.Column('requires_approval', sa.Boolean(), server_default=sa.text('false'), nullable=False),
        sa.Column('category', postgresql.ENUM('topology', 'ipam', 'monitoring', 'security', 'diagnostics', 'cloud', 'automation', name='aitoolcategoryenum', create_type=False), nullable=False),
        sa.Column('is_enabled', sa.Boolean(), server_default=sa.text('true'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('name'),
    )
    op.create_index('ix_ai_tools_category', 'ai_tools', ['category'])
    op.create_index('ix_ai_tools_enabled', 'ai_tools', ['is_enabled'], postgresql_where=sa.text('is_enabled = TRUE'))

    # automation_jobs
    op.create_table(
        'automation_jobs',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('name', sa.String(length=200), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('job_type', postgresql.ENUM('diagnostic', 'validation', 'alert_generation', 'connectivity_test', 'report_generation', name='automationjobtypeenum', create_type=False), nullable=False),
        sa.Column('schedule_cron', sa.String(length=100), nullable=True),
        sa.Column('parameters', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column('target_nodes', postgresql.ARRAY(postgresql.UUID(as_uuid=True)), nullable=False, server_default=sa.text("'{}'::uuid[]")),
        sa.Column('is_enabled', sa.Boolean(), server_default=sa.text('true'), nullable=False),
        sa.Column('requires_approval', sa.Boolean(), server_default=sa.text('false'), nullable=False),
        sa.Column('dry_run_by_default', sa.Boolean(), server_default=sa.text('true'), nullable=False),
        sa.Column('created_by', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['created_by'], ['users.id'], ),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_automation_jobs_enabled', 'automation_jobs', ['is_enabled'], postgresql_where=sa.text('is_enabled = TRUE'))
    op.create_index('ix_automation_jobs_schedule', 'automation_jobs', ['schedule_cron'], postgresql_where=sa.text('schedule_cron IS NOT NULL'))

    # automation_runs
    op.create_table(
        'automation_runs',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('job_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('status', postgresql.ENUM('pending', 'waiting_approval', 'running', 'completed', 'failed', 'cancelled', name='automationrunstatusenum', create_type=False), server_default=sa.text("'pending'::automationrunstatusenum"), nullable=False),
        sa.Column('trigger_type', postgresql.ENUM('manual', 'scheduled', 'event_driven', name='automationtriggertypeenum', create_type=False), nullable=False),
        sa.Column('parameters', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column('dry_run', sa.Boolean(), server_default=sa.text('true'), nullable=False),
        sa.Column('approval_requested_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('approved_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('approved_by', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('result_summary', sa.Text(), nullable=True),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['approved_by'], ['users.id'], ),
        sa.ForeignKeyConstraint(['job_id'], ['automation_jobs.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_automation_runs_job', 'automation_runs', ['job_id'])
    op.create_index('ix_automation_runs_status', 'automation_runs', ['status'])
    op.create_index('ix_automation_runs_time', 'automation_runs', ['created_at'], postgresql_ops={'created_at': 'DESC'})

    # approval_requests
    op.create_table(
        'approval_requests',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('run_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('requested_by', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('approvers', postgresql.ARRAY(postgresql.UUID(as_uuid=True)), nullable=False, server_default=sa.text("'{}'::uuid[]")),
        sa.Column('approval_type', postgresql.ENUM('any', 'all', 'majority', name='approvaltypeenum', create_type=False), nullable=False),
        sa.Column('status', postgresql.ENUM('pending', 'approved', 'rejected', 'expired', name='approvalstatusenum', create_type=False), server_default=sa.text("'pending'::approvalstatusenum"), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('resolved_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['requested_by'], ['users.id'], ),
        sa.ForeignKeyConstraint(['run_id'], ['automation_runs.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_approval_requests_run', 'approval_requests', ['run_id'])
    op.create_index('ix_approval_requests_status', 'approval_requests', ['status'])

    # audit_logs
    op.create_table(
        'audit_logs',
        sa.Column('id', sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column('user_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('action', sa.String(length=100), nullable=False),
        sa.Column('resource_type', sa.String(length=50), nullable=True),
        sa.Column('resource_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('old_values', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('new_values', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('ip_address', postgresql.INET(), nullable=True),
        sa.Column('user_agent', sa.Text(), nullable=True),
        sa.Column('request_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('status', sa.String(length=20), nullable=True),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_audit_logs_user_time', 'audit_logs', ['user_id', 'created_at'], postgresql_ops={'created_at': 'DESC'})
    op.create_index('ix_audit_logs_resource_time', 'audit_logs', ['resource_type', 'resource_id', 'created_at'], postgresql_ops={'created_at': 'DESC'})
    op.create_index('ix_audit_logs_action_time', 'audit_logs', ['action', 'created_at'], postgresql_ops={'created_at': 'DESC'})
    op.create_index('ix_audit_logs_request', 'audit_logs', ['request_id'])

    # cloud_providers
    op.create_table(
        'cloud_providers',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('name', sa.String(length=100), nullable=False),
        sa.Column('provider_type', postgresql.ENUM('aws', 'azure', 'gcp', 'simulated', name='cloudprovidertypeenum', create_type=False), nullable=False),
        sa.Column('region', sa.String(length=100), nullable=True),
        sa.Column('credentials_ref', sa.String(length=200), nullable=True),
        sa.Column('is_simulated', sa.Boolean(), server_default=sa.text('false'), nullable=False),
        sa.Column('is_active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
        sa.Column('config', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column('created_by', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['created_by'], ['users.id'], ),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_cloud_providers_type', 'cloud_providers', ['provider_type'])
    op.create_index('ix_cloud_providers_active', 'cloud_providers', ['is_active'], postgresql_where=sa.text('is_active = TRUE'))

    # cloud_resources
    op.create_table(
        'cloud_resources',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('provider_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('resource_type', sa.String(length=100), nullable=False),
        sa.Column('resource_id', sa.String(length=200), nullable=False),
        sa.Column('name', sa.String(length=200), nullable=True),
        sa.Column('region', sa.String(length=100), nullable=True),
        sa.Column('properties', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column('tags', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column('node_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('last_synced_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['node_id'], ['network_nodes.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['provider_id'], ['cloud_providers.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('provider_id', 'resource_type', 'resource_id', name='uq_cloud_resource_unique'),
    )
    op.create_index('ix_cloud_resources_provider', 'cloud_resources', ['provider_id'])
    op.create_index('ix_cloud_resources_type', 'cloud_resources', ['resource_type'])
    op.create_index('ix_cloud_resources_node', 'cloud_resources', ['node_id'])


def downgrade() -> None:
    # Drop tables in reverse order
    op.drop_table('cloud_resources')
    op.drop_table('cloud_providers')
    op.drop_table('audit_logs')
    op.drop_table('approval_requests')
    op.drop_table('automation_runs')
    op.drop_table('automation_jobs')
    op.drop_table('ai_tools')
    op.drop_table('ai_messages')
    op.drop_table('ai_conversations')
    op.drop_table('diagnostic_reports')
    op.drop_table('diagnostic_results')
    op.drop_table('diagnostic_runs')
    op.drop_table('diagnostic_checks')
    op.drop_table('security_alerts')
    op.drop_table('detection_rules')
    op.drop_table('security_events')
    op.drop_table('alerts')
    op.drop_table('alert_rules')
    op.drop_table('device_metrics')
    op.drop_table('metric_definitions')
    op.drop_table('ip_reservations')
    op.drop_table('ip_addresses')
    op.drop_table('subnets')
    op.drop_table('ip_networks')
    op.drop_table('node_status_history')
    op.drop_table('network_connections')
    op.drop_table('network_nodes')
    op.drop_table('sessions')
    op.drop_table('api_keys')
    op.drop_table('user_roles')
    op.drop_table('roles')
    op.drop_table('users')

    # Drop enum types
    op.execute("DROP TYPE IF EXISTS cloudprovidertypeenum")
    op.execute("DROP TYPE IF EXISTS impairmenttypeenum")
    op.execute("DROP TYPE IF EXISTS simulationstatusenum")
    op.execute("DROP TYPE IF EXISTS simulationengineenum")
    op.execute("DROP TYPE IF EXISTS approvaltypeenum")
    op.execute("DROP TYPE IF EXISTS approvalstatusenum")
    op.execute("DROP TYPE IF EXISTS automationtriggertypeenum")
    op.execute("DROP TYPE IF EXISTS automationrunstatusenum")
    op.execute("DROP TYPE IF EXISTS automationjobtypeenum")
    op.execute("DROP TYPE IF EXISTS aitoolcategoryenum")
    op.execute("DROP TYPE IF EXISTS aimessageroleenum")
    op.execute("DROP TYPE IF EXISTS diagnosticseverityenum")
    op.execute("DROP TYPE IF EXISTS diagnosticresultstatusenum")
    op.execute("DROP TYPE IF EXISTS diagnosticrunstatusenum")
    op.execute("DROP TYPE IF EXISTS diagnosticchecktypeenum")
    op.execute("DROP TYPE IF EXISTS detectionruletypeenum")
    op.execute("DROP TYPE IF EXISTS securityalertstatusenum")
    op.execute("DROP TYPE IF EXISTS securityeventseverityenum")
    op.execute("DROP TYPE IF EXISTS alertconditionenum")
    op.execute("DROP TYPE IF EXISTS alertstatusenum")
    op.execute("DROP TYPE IF EXISTS alertseverityenum")
    op.execute("DROP TYPE IF EXISTS allocationtypeenum")
    op.execute("DROP TYPE IF EXISTS ipstatusenum")
    op.execute("DROP TYPE IF EXISTS connectionstatusenum")
    op.execute("DROP TYPE IF EXISTS connectiontypeenum")
    op.execute("DROP TYPE IF EXISTS nodestatusenum")
    op.execute("DROP TYPE IF EXISTS nodetypeenum")