"""Hourly metric rollups

Revision ID: a6b0c2d4e8f9
Revises: f5a9b1c3d7e8
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "a6b0c2d4e8f9"
down_revision = "f5a9b1c3d7e8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "metric_rollups_hourly",
        sa.Column("node_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("network_nodes.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("metric_definition_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("metric_definitions.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("interface", sa.String(100), primary_key=True, server_default=""),
        sa.Column("bucket", sa.DateTime(timezone=True), primary_key=True),
        sa.Column("avg_value", sa.Float(), nullable=False),
        sa.Column("min_value", sa.Float(), nullable=False),
        sa.Column("max_value", sa.Float(), nullable=False),
        sa.Column("samples", sa.Integer(), nullable=False),
    )
    op.create_index("ix_metric_rollups_bucket", "metric_rollups_hourly", ["bucket"])
    op.create_index("ix_metric_rollups_definition", "metric_rollups_hourly", ["metric_definition_id"])


def downgrade() -> None:
    op.drop_table("metric_rollups_hourly")
