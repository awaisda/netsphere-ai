"""Add network_nodes.snmp_config_encrypted

Revision ID: f8a3b5c7d9e1
Revises: e7f2a4b9c1d5
"""
import sqlalchemy as sa
from alembic import op

revision = "f8a3b5c7d9e1"
down_revision = "e7f2a4b9c1d5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("network_nodes", sa.Column("snmp_config_encrypted", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("network_nodes", "snmp_config_encrypted")
