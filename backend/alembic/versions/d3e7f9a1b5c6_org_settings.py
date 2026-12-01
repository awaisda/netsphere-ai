"""Add org_settings (installation-wide switches)

Revision ID: d3e7f9a1b5c6
Revises: c2d6e8f0a4b5
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "d3e7f9a1b5c6"
down_revision = "c2d6e8f0a4b5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "org_settings",
        sa.Column("key", sa.String(100), primary_key=True),
        sa.Column("value", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("updated_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_org_settings_updated_by", "org_settings", ["updated_by"])


def downgrade() -> None:
    op.drop_table("org_settings")
