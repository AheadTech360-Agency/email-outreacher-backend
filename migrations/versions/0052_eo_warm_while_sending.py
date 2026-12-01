"""Warm while sending (specs/007-warm-while-sending): a sending mailbox can keep warming while it sends. One switch per
mailbox, off for every existing and new mailbox.

Revision ID: 0052
Revises: 0051
Create Date: 2026-11-30 20:00:00.000000

Only our eo_ tables. The schema is the one this database uses (models.TABLE_SCHEMA).
"""

import sqlalchemy as sa
from alembic import op

from models import TABLE_SCHEMA

revision = "0052"
down_revision = "0051"
branch_labels = None
depends_on = None

T = TABLE_SCHEMA


def upgrade() -> None:
    op.add_column("eo_sender_accounts", sa.Column("warm_while_sending", sa.Boolean(), nullable=False, server_default=sa.false()), schema=T)


def downgrade() -> None:
    op.drop_column("eo_sender_accounts", "warm_while_sending", schema=T)
