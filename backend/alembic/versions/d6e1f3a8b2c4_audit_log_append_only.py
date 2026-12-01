"""Make audit_logs append-only (DB trigger)

Revision ID: d6e1f3a8b2c4
Revises: c5d2e7a9f1b3
"""
from alembic import op

revision = "d6e1f3a8b2c4"
down_revision = "c5d2e7a9f1b3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from app.core.audit import APPEND_ONLY_SQL

    for statement in APPEND_ONLY_SQL:
        op.execute(statement)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS audit_logs_no_truncate ON audit_logs")
    op.execute("DROP TRIGGER IF EXISTS audit_logs_no_change ON audit_logs")
    op.execute("DROP FUNCTION IF EXISTS audit_logs_append_only()")
