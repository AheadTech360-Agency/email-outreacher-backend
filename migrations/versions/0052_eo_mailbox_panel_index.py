"""Mailbox panel (specs/006-mailbox-panel): one index for a mailbox's sends and failures over a time range. Nothing
else: the panel only reads what Phases 0–4 and warm-up record.

Revision ID: 0052
Revises: 0051
Create Date: 2026-11-30 12:00:00.000000

Only our eo_ tables. The schema is the one this database uses (models.TABLE_SCHEMA).
"""

from alembic import op

from models import TABLE_SCHEMA

revision = "0052"
down_revision = "0051"
branch_labels = None
depends_on = None

T = TABLE_SCHEMA


def upgrade() -> None:
    op.create_index("eo_step_runs_sender_ran_idx", "eo_step_runs", ["sender_account_id", "ran_at"], schema=T)


def downgrade() -> None:
    op.drop_index("eo_step_runs_sender_ran_idx", table_name="eo_step_runs", schema=T, if_exists=True)
