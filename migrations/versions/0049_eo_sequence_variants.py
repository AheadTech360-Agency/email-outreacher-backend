"""Sequence variety and follow-up branches (specs/004-sequence-variants): A/B variants of a campaign step and how a
step splits leads across them, subsequences (a trigger and a few emails in the same thread) and each lead's run through
one, and on each step run which variant or subsequence email it was.

Revision ID: 0049
Revises: 0048
Create Date: 2026-11-27 12:00:00.000000

Only our eo_ tables. No backfill: existing steps have no variant rows (they send their own text, exactly as before),
existing runs no variant, and no campaign has a subsequence. The schema is the one this database uses
(models.TABLE_SCHEMA).
"""

import logging

import sqlalchemy as sa
from alembic import op

from models import OUTREACH_SCHEMA, TABLE_SCHEMA

revision = "0049"
down_revision = "0048"
branch_labels = None
depends_on = None

T = TABLE_SCHEMA
log = logging.getLogger("alembic.0049")


def _q(table: str) -> str:
    return f'"{OUTREACH_SCHEMA}"."{table}"'


def _fk(table: str) -> str:
    return f"{OUTREACH_SCHEMA}.{table}.id"


def upgrade() -> None:
    op.add_column("eo_sequence_steps", sa.Column("split", sa.Text(), server_default="equal", nullable=False), schema=T)
    op.create_check_constraint("eo_sequence_steps_split_check", "eo_sequence_steps", "split in ('equal', 'percent')", schema=T)

    op.create_table(
        "eo_step_variants",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("step_id", sa.Uuid(), sa.ForeignKey(_fk("eo_sequence_steps"), ondelete="CASCADE"), nullable=False),
        sa.Column("letter", sa.Text(), nullable=False),
        sa.Column("subject", sa.Text(), server_default="", nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("weight", sa.SmallInteger(), server_default="1", nullable=False),
        sa.Column("paused", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("letter in ('A', 'B', 'C', 'D', 'E')", name="eo_step_variants_letter_check"),
        sa.CheckConstraint("weight between 1 and 100", name="eo_step_variants_weight_check"),
        sa.UniqueConstraint("step_id", "letter", name="eo_step_variants_step_letter_key"),
        schema=T,
    )

    op.create_table(
        "eo_subsequences",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("workspace_id", sa.Uuid(), sa.ForeignKey(_fk("eo_workspaces"), ondelete="CASCADE"), nullable=False),
        sa.Column("sequence_id", sa.Uuid(), sa.ForeignKey(_fk("eo_sequences"), ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("trigger", sa.Text(), nullable=False),
        sa.Column("tag", sa.Text(), nullable=True),
        sa.Column("ai_tags", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("phrase", sa.Text(), nullable=True),
        sa.Column("continue_on_reply", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("status", sa.Text(), server_default="active", nullable=False),
        sa.Column("position", sa.SmallInteger(), server_default="1", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("trigger in ('tag', 'no_reply', 'phrase')", name="eo_subsequences_trigger_check"),
        sa.CheckConstraint("status in ('active', 'paused')", name="eo_subsequences_status_check"),
        sa.CheckConstraint("char_length(name) between 1 and 80", name="eo_subsequences_name_check"),
        sa.CheckConstraint(
            # coalesce: a NULL would make the whole check unknown, and Postgres lets unknown through.
            "(trigger = 'tag' and coalesce(tag, '') in ('interested', 'not_interested', 'neutral', 'out_of_office') and phrase is null)"
            " or (trigger = 'phrase' and tag is null and coalesce(char_length(phrase), 0) between 2 and 100)"
            " or (trigger = 'no_reply' and tag is null and phrase is null)",
            name="eo_subsequences_trigger_fields_check",
        ),
        sa.UniqueConstraint("sequence_id", "name", name="eo_subsequences_sequence_name_key"),
        schema=T,
    )

    op.create_table(
        "eo_subsequence_steps",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("subsequence_id", sa.Uuid(), sa.ForeignKey(_fk("eo_subsequences"), ondelete="CASCADE"), nullable=False),
        sa.Column("step_order", sa.SmallInteger(), nullable=False),
        sa.Column("delay_days", sa.SmallInteger(), server_default="0", nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.CheckConstraint("step_order between 1 and 5", name="eo_subsequence_steps_order_check"),
        sa.CheckConstraint("delay_days between 0 and 90", name="eo_subsequence_steps_delay_check"),
        sa.UniqueConstraint("subsequence_id", "step_order", name="eo_subsequence_steps_order_key"),
        schema=T,
    )

    op.create_table(
        "eo_subsequence_runs",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("workspace_id", sa.Uuid(), sa.ForeignKey(_fk("eo_workspaces"), ondelete="CASCADE"), nullable=False),
        sa.Column("subsequence_id", sa.Uuid(), sa.ForeignKey(_fk("eo_subsequences"), ondelete="CASCADE"), nullable=False),
        sa.Column("enrollment_id", sa.Uuid(), sa.ForeignKey(_fk("eo_enrollments"), ondelete="CASCADE"), nullable=False),
        sa.Column("lead_id", sa.Uuid(), sa.ForeignKey(_fk("eo_leads"), ondelete="CASCADE"), nullable=False),
        sa.Column("trigger_event_id", sa.Uuid(), sa.ForeignKey(_fk("eo_inbound_events"), ondelete="SET NULL"), nullable=True),
        sa.Column("status", sa.Text(), server_default="active", nullable=False),
        sa.Column("stop_reason", sa.Text(), nullable=True),
        sa.Column("next_step_order", sa.SmallInteger(), server_default="1", nullable=False),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("status in ('active', 'completed', 'stopped')", name="eo_subsequence_runs_status_check"),
        sa.UniqueConstraint("subsequence_id", "enrollment_id", name="eo_subsequence_runs_once_key"),
        schema=T,
    )
    op.create_index("eo_subsequence_runs_due_idx", "eo_subsequence_runs", ["status", "next_run_at"], schema=T)

    op.add_column("eo_step_runs", sa.Column("variant_id", sa.Uuid(), sa.ForeignKey(_fk("eo_step_variants"), ondelete="SET NULL"), nullable=True), schema=T)
    op.add_column("eo_step_runs", sa.Column("variant", sa.Text(), nullable=True), schema=T)
    op.add_column("eo_step_runs", sa.Column("subsequence_id", sa.Uuid(), sa.ForeignKey(_fk("eo_subsequences"), ondelete="SET NULL"), nullable=True), schema=T)
    op.add_column("eo_step_runs", sa.Column("subsequence_step", sa.SmallInteger(), nullable=True), schema=T)
    op.create_index("eo_step_runs_step_variant_idx", "eo_step_runs", ["step_id", "variant_id"], schema=T)

    # Existing text that already looks like spintax ({…|…}) would start varying: count it, change nothing (plan Risks).
    found = op.get_bind().execute(sa.text(
        f"select count(*) from {_q('eo_sequence_steps')} where subject ~ '\\{{[^{{}}]*\\|[^{{}}]*\\}}' or body ~ '\\{{[^{{}}]*\\|[^{{}}]*\\}}'"
    )).scalar()  # fmt: skip
    if found:
        log.warning("%d existing campaign step(s) contain {…|…}: they will now vary (spintax). Escape with \\{ \\| \\} to keep them literal.", found)


def downgrade() -> None:
    op.drop_index("eo_step_runs_step_variant_idx", "eo_step_runs", schema=T, if_exists=True)
    for col in ("subsequence_step", "subsequence_id", "variant", "variant_id"):
        op.drop_column("eo_step_runs", col, schema=T)
    op.drop_index("eo_subsequence_runs_due_idx", "eo_subsequence_runs", schema=T, if_exists=True)
    op.drop_table("eo_subsequence_runs", schema=T)
    op.drop_table("eo_subsequence_steps", schema=T)
    op.drop_table("eo_subsequences", schema=T)
    op.drop_table("eo_step_variants", schema=T)
    op.drop_constraint("eo_sequence_steps_split_check", "eo_sequence_steps", schema=T, type_="check")
    op.drop_column("eo_sequence_steps", "split", schema=T)
