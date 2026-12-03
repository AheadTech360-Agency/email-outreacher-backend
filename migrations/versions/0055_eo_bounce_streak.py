"""Coldbrew's flow on its own sending (specs/010-coldbrew-own-sending): a campaign pauses after three bounces in a row.
It keeps the count since its last sent email, and why it was paused automatically.

Revision ID: 0055
Revises: 0054
Create Date: 2026-12-02 10:00:00.000000

Only our eo_ tables. The schema is the one this database uses (models.TABLE_SCHEMA).
"""

import sqlalchemy as sa
from alembic import op

from models import TABLE_SCHEMA

revision = "0055"
down_revision = "0054"
branch_labels = None
depends_on = None

T = TABLE_SCHEMA


def upgrade() -> None:
    op.add_column("eo_sequences", sa.Column("bounce_streak", sa.SmallInteger(), nullable=False, server_default="0"), schema=T)
    op.add_column("eo_sequences", sa.Column("pause_reason", sa.Text(), nullable=True), schema=T)


def downgrade() -> None:
    op.drop_column("eo_sequences", "pause_reason", schema=T)
    op.drop_column("eo_sequences", "bounce_streak", schema=T)
