"""Add syslog_events

Revision ID: a9b4c6d8e0f2
Revises: f8a3b5c7d9e1
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "a9b4c6d8e0f2"
down_revision = "f8a3b5c7d9e1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "syslog_events",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source_ip", postgresql.INET(), nullable=False),
        sa.Column("node_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("network_nodes.id", ondelete="SET NULL"), nullable=True),
        sa.Column("facility", sa.Integer(), nullable=False),
        sa.Column("severity", sa.Integer(), nullable=False),
        sa.Column("hostname", sa.String(255), nullable=True),
        sa.Column("app_name", sa.String(255), nullable=True),
        sa.Column("message", sa.Text(), nullable=False),
    )
    op.create_index("ix_syslog_events_received", "syslog_events", ["received_at"])
    op.create_index("ix_syslog_events_node_time", "syslog_events", ["node_id", "received_at"])
    op.create_index("ix_syslog_events_source", "syslog_events", ["source_ip"])


def downgrade() -> None:
    op.drop_table("syslog_events")
