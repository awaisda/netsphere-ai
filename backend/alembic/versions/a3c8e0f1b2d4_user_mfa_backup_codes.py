"""Add users.mfa_backup_codes

MFA enrolment returned backup codes but the column to store their hashes was
missing, so they were silently discarded and could never be used.

Revision ID: a3c8e0f1b2d4
Revises: 7b2e91c4d5a0
Create Date: 2026-11-25 12:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "a3c8e0f1b2d4"
down_revision: Union[str, None] = "7b2e91c4d5a0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("mfa_backup_codes", postgresql.ARRAY(sa.String(length=100)), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "mfa_backup_codes")
