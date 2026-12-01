"""Syslog pattern rules

Revision ID: b7c1d3e5f9a0
Revises: a6b0c2d4e8f9
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "b7c1d3e5f9a0"
down_revision = "a6b0c2d4e8f9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "log_rules",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False, unique=True),
        sa.Column("pattern", sa.String(200), nullable=False),
        sa.Column("max_severity", sa.Integer(), nullable=True),
        sa.Column("min_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("window_seconds", sa.Integer(), nullable=False, server_default="300"),
        sa.Column("alert_severity", sa.String(20), nullable=False, server_default="warning"),
        sa.Column("is_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("log_rules")
