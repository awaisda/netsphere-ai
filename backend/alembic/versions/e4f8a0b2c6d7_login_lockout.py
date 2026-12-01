"""Account lockout columns on users

Revision ID: e4f8a0b2c6d7
Revises: d3e7f9a1b5c6
"""
import sqlalchemy as sa
from alembic import op

revision = "e4f8a0b2c6d7"
down_revision = "d3e7f9a1b5c6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("failed_login_count", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("users", sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "locked_until")
    op.drop_column("users", "failed_login_count")
