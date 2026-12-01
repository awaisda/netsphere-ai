"""Add config_snapshots and network_nodes.ssh_config_encrypted

Revision ID: b1c5d7e9f3a4
Revises: a9b4c6d8e0f2
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "b1c5d7e9f3a4"
down_revision = "a9b4c6d8e0f2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("network_nodes", sa.Column("ssh_config_encrypted", sa.Text(), nullable=True))
    op.create_table(
        "config_snapshots",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("node_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("network_nodes.id", ondelete="CASCADE"), nullable=False),
        sa.Column("taken_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("content_encrypted", sa.Text(), nullable=False),
    )
    op.create_index("ix_config_snapshots_node_time", "config_snapshots", ["node_id", "taken_at"])


def downgrade() -> None:
    op.drop_table("config_snapshots")
    op.drop_column("network_nodes", "ssh_config_encrypted")
