"""Index the 20 foreign-key columns that had none

Revision ID: e7f2a4b9c1d5
Revises: d6e1f3a8b2c4
"""
from alembic import op

revision = "e7f2a4b9c1d5"
down_revision = "d6e1f3a8b2c4"
branch_labels = None
depends_on = None

# (table, column) - frozen copy; do not import from app.models.
COLUMNS = [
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


def upgrade() -> None:
    for table, column in COLUMNS:
        op.create_index(f"ix_{table}_{column}", table, [column])


def downgrade() -> None:
    for table, column in reversed(COLUMNS):
        op.drop_index(f"ix_{table}_{column}", table_name=table)
