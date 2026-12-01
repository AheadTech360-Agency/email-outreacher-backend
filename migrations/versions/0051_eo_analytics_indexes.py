"""Sending analytics (specs/005-sending-analytics): three indexes for the counts the analytics views make by workspace
and time. Nothing else: analytics only reads what Phases 1–3 record.

Revision ID: 0051
Revises: 0050
Create Date: 2026-11-29 12:00:00.000000

Only our eo_ tables. The schema is the one this database uses (models.TABLE_SCHEMA).
"""

from alembic import op

from models import TABLE_SCHEMA

revision = "0051"
down_revision = "0050"
branch_labels = None
depends_on = None

T = TABLE_SCHEMA

INDEXES = [
    ("eo_step_runs_workspace_ran_idx", "eo_step_runs", ["workspace_id", "ran_at"]),
    ("eo_inbound_events_workspace_received_idx", "eo_inbound_events", ["workspace_id", "received_at"]),
    ("eo_exclusions_sequence_created_idx", "eo_exclusions", ["sequence_id", "created_at"]),
]


def upgrade() -> None:
    for name, table, columns in INDEXES:
        op.create_index(name, table, columns, schema=T)


def downgrade() -> None:
    for name, table, _ in INDEXES:
        op.drop_index(name, table_name=table, schema=T, if_exists=True)
