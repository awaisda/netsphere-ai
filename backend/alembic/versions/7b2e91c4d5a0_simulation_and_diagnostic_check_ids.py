"""Add simulation lab tables and diagnostic_runs.check_ids

The models gained SimulationTopology / NetworkImpairment and
DiagnosticRun.check_ids after the initial migration was generated, so a
database built with `alembic upgrade head` was missing them.

Revision ID: 7b2e91c4d5a0
Revises: 054de15379c9
Create Date: 2026-11-25 10:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "7b2e91c4d5a0"
down_revision: Union[str, None] = "054de15379c9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _enum(*values: str, name: str) -> postgresql.ENUM:
    # The enum types already exist (created in the initial migration).
    return postgresql.ENUM(*values, name=name, create_type=False)


def upgrade() -> None:
    op.add_column(
        "diagnostic_runs",
        sa.Column(
            "check_ids",
            postgresql.ARRAY(postgresql.UUID(as_uuid=True)),
            nullable=False,
            server_default=sa.text("'{}'::uuid[]"),
        ),
    )

    op.create_table(
        "simulation_topologies",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "engine",
            _enum("docker", "mininet", name="simulationengineenum"),
            nullable=False,
            server_default=sa.text("'docker'::simulationengineenum"),
        ),
        sa.Column(
            "status",
            _enum("defined", "deploying", "running", "stopped", "error", name="simulationstatusenum"),
            nullable=False,
            server_default=sa.text("'defined'::simulationstatusenum"),
        ),
        sa.Column("topology_definition", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("deploy_details", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "created_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("deployed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    op.create_index("ix_simulation_topologies_status", "simulation_topologies", ["status"])
    op.create_index("ix_simulation_topologies_created_by", "simulation_topologies", ["created_by"])

    op.create_table(
        "network_impairments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "topology_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("simulation_topologies.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "type",
            _enum("latency", "packet_loss", "bandwidth_limit", "partition", name="impairmenttypeenum"),
            nullable=False,
        ),
        sa.Column("target", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("parameters", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_network_impairments_topology", "network_impairments", ["topology_id"])
    op.create_index("ix_network_impairments_active", "network_impairments", ["topology_id", "active"])


def downgrade() -> None:
    op.drop_index("ix_network_impairments_active", table_name="network_impairments")
    op.drop_index("ix_network_impairments_topology", table_name="network_impairments")
    op.drop_table("network_impairments")
    op.drop_index("ix_simulation_topologies_created_by", table_name="simulation_topologies")
    op.drop_index("ix_simulation_topologies_status", table_name="simulation_topologies")
    op.drop_table("simulation_topologies")
    op.drop_column("diagnostic_runs", "check_ids")
