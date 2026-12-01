"""Security and team (specs/008-security-team): outbound webhook endpoints and their deliveries, and read-only
workspace API keys. Sessions and the team use existing records (Supabase Auth's sessions, eo_users).

Revision ID: 0053
Revises: 0052
Create Date: 2026-12-01 09:00:00.000000

Only our eo_ tables. The schema is the one this database uses (models.TABLE_SCHEMA).
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

from models import OUTREACH_SCHEMA, TABLE_SCHEMA

revision = "0053"
down_revision = "0052"
branch_labels = None
depends_on = None

T = TABLE_SCHEMA


def _fk(table: str) -> str:
    return f"{OUTREACH_SCHEMA}.{table}.id"


def _created() -> sa.Column:
    return sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def upgrade() -> None:
    op.create_table(
        "eo_webhook_endpoints",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("workspace_id", sa.Uuid(), sa.ForeignKey(_fk("eo_workspaces"), ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("events", sa.ARRAY(sa.Text()), nullable=False),
        sa.Column("status", sa.Text(), server_default="active", nullable=False),
        sa.Column("secret_id", sa.Uuid(), nullable=True),
        sa.Column("created_by", sa.Uuid(), sa.ForeignKey(_fk("eo_users"), ondelete="SET NULL"), nullable=True),
        _created(),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("status in ('active', 'paused')", name="eo_webhook_endpoints_status_check"),
        sa.CheckConstraint("cardinality(events) >= 1", name="eo_webhook_endpoints_events_check"),
        schema=T,
    )
    op.create_table(
        "eo_webhook_deliveries",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("endpoint_id", sa.Uuid(), sa.ForeignKey(_fk("eo_webhook_endpoints"), ondelete="CASCADE"), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("event", sa.Text(), nullable=False),
        sa.Column("payload", JSONB(), nullable=False),
        sa.Column("status", sa.Text(), server_default="pending", nullable=False),
        sa.Column("attempts", sa.SmallInteger(), server_default="0", nullable=False),
        sa.Column("next_try_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_code", sa.Integer(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        _created(),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("status in ('pending', 'delivered', 'failed')", name="eo_webhook_deliveries_status_check"),
        schema=T,
    )
    op.create_index("eo_webhook_deliveries_due_idx", "eo_webhook_deliveries", ["status", "next_try_at"], schema=T)
    op.create_index("eo_webhook_deliveries_endpoint_idx", "eo_webhook_deliveries", ["endpoint_id", "created_at"], schema=T)
    op.create_table(
        "eo_api_keys",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("workspace_id", sa.Uuid(), sa.ForeignKey(_fk("eo_workspaces"), ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("prefix", sa.Text(), nullable=False),
        sa.Column("key_hash", sa.Text(), nullable=False, unique=True),
        sa.Column("created_by", sa.Uuid(), sa.ForeignKey(_fk("eo_users"), ondelete="SET NULL"), nullable=True),
        _created(),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("char_length(name) between 1 and 80", name="eo_api_keys_name_check"),
        schema=T,
    )


def downgrade() -> None:
    op.drop_table("eo_api_keys", schema=T)
    op.drop_table("eo_webhook_deliveries", schema=T)
    op.drop_table("eo_webhook_endpoints", schema=T)
