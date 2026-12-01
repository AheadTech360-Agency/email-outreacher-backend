"""Sending rules (specs/002-sending-rules): each campaign's stop rules, company stop, send priority, daily limit, send
delay, unsubscribe link, recipient name and mailbox selection; mailbox tags; the bounce list; and the do-not-contact
list's "Unsubscribed" reason with where each entry came from.

Revision ID: 0046
Revises: 0045
Create Date: 2026-11-25 23:30:00.000000

Only our eo_ tables. Every new campaign column has a server default that keeps existing campaigns exactly as they
behave today (stop on everything, no company stop, no unsubscribe link in the body, every connected mailbox); the API
uses different defaults for campaigns created from now on. The stop trigger itself changes in 0047.

Check constraints are found by what they check, not by name, because their names differ between the shared database
and Coldbrew's own (which was built from a copy). The schema is the one this database uses (models.TABLE_SCHEMA).
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, UUID

from models import OUTREACH_SCHEMA, TABLE_SCHEMA

revision = "0046"
down_revision = "0045"
branch_labels = None
depends_on = None

T = TABLE_SCHEMA


def _qualified(table: str) -> str:
    return f'"{OUTREACH_SCHEMA}"."{table}"'


def _replace_check(table: str, column: str, expression: str) -> None:
    """Drop every check constraint on `table` that checks `column` alone, then add `expression` as `<table>_<column>_check`."""
    bind = op.get_bind()
    names = bind.execute(sa.text(
        "select conname from pg_constraint where conrelid = cast(:t as regclass) and contype = 'c' "
        "and pg_get_constraintdef(oid) ~ :col"
    ), {"t": _qualified(table), "col": rf"\m{column}\M"}).scalars().all()  # fmt: skip
    for name in names:
        op.execute(f'alter table {_qualified(table)} drop constraint "{name}"')
    op.execute(f'alter table {_qualified(table)} add constraint "{table}_{column}_check" check ({expression})')


def upgrade() -> None:
    # Campaign rules (data-model §1).
    cols = [
        sa.Column("stop_on_reply", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("stop_on_bounce", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("stop_on_unsubscribe", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("stop_company", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("send_priority", sa.Text(), server_default="followups", nullable=False),
        sa.Column("daily_limit", sa.Integer(), nullable=True),
        sa.Column("min_gap_minutes", sa.Integer(), nullable=True),
        sa.Column("max_gap_minutes", sa.Integer(), nullable=True),
        sa.Column("unsubscribe_link", sa.Text(), server_default="off", nullable=False),
        sa.Column("unsubscribe_text", sa.Text(), server_default="Unsubscribe", nullable=False),
        sa.Column("include_recipient_name", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("sender_tags", ARRAY(sa.Text()), server_default=sa.text("'{}'::text[]"), nullable=False),
        sa.Column("sender_ids", ARRAY(UUID(as_uuid=True)), server_default=sa.text("'{}'::uuid[]"), nullable=False),
    ]
    for col in cols:
        op.add_column("eo_sequences", col, schema=T)
    for name, expr in (
        ("send_priority", "send_priority in ('followups', 'new_first')"),
        ("daily_limit", "daily_limit is null or daily_limit between 1 and 10000"),
        ("gap", "(min_gap_minutes is null and max_gap_minutes is null) or "
                "(min_gap_minutes between 1 and 240 and max_gap_minutes between 1 and 240 and min_gap_minutes <= max_gap_minutes)"),
        ("unsubscribe_link", "unsubscribe_link in ('off', 'all', 'first')"),
        ("unsubscribe_text", "char_length(unsubscribe_text) between 1 and 60"),
    ):  # fmt: skip
        op.create_check_constraint(f"eo_sequences_{name}_check", "eo_sequences", expr, schema=T)

    # Mailbox tags (data-model §2).
    op.add_column("eo_sender_accounts", sa.Column("tags", ARRAY(sa.Text()), server_default=sa.text("'{}'::text[]"), nullable=False), schema=T)
    op.create_check_constraint("eo_sender_accounts_tags_check", "eo_sender_accounts", "cardinality(tags) <= 10", schema=T)

    # The bounce list (data-model §3): one list for every workspace, like the do-not-contact list.
    op.create_table(
        "eo_bounces",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("key_type", sa.Text(), nullable=False),
        sa.Column("key_value", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("detail", sa.Text(), server_default="", nullable=False),
        sa.Column("sequence_id", sa.Uuid(), sa.ForeignKey(f"{OUTREACH_SCHEMA}.eo_sequences.id", ondelete="SET NULL"), nullable=True),
        sa.Column("lead_id", sa.Uuid(), sa.ForeignKey(f"{OUTREACH_SCHEMA}.eo_leads.id", ondelete="SET NULL"), nullable=True),
        sa.Column("added_by", sa.Uuid(), sa.ForeignKey(f"{OUTREACH_SCHEMA}.eo_users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("key_type in ('email', 'domain')", name="eo_bounces_key_type_check"),
        sa.CheckConstraint("source in ('send_refused', 'delivery_notice', 'manual')", name="eo_bounces_source_check"),
        sa.UniqueConstraint("key_type", "key_value", name="eo_bounces_key_key"),
        schema=T,
    )

    # The do-not-contact list (= the blacklist, user's decision 2026-11-25): "Unsubscribed", and where an entry came from.
    _replace_check("eo_exclusions", "reason", "reason in ('current_client', 'past_client', 'do_not_contact', 'competitor', 'other', 'unsubscribed')")
    op.add_column("eo_exclusions", sa.Column("source", sa.Text(), nullable=True), schema=T)
    op.add_column("eo_exclusions", sa.Column("lead_id", sa.Uuid(), sa.ForeignKey(f"{OUTREACH_SCHEMA}.eo_leads.id", ondelete="SET NULL"), nullable=True), schema=T)
    op.add_column("eo_exclusions", sa.Column("sequence_id", sa.Uuid(), sa.ForeignKey(f"{OUTREACH_SCHEMA}.eo_sequences.id", ondelete="SET NULL"), nullable=True), schema=T)
    op.create_check_constraint("eo_exclusions_source_check", "eo_exclusions",
                               "source is null or source in ('unsubscribe_link', 'reply_classification', 'manual')", schema=T)  # fmt: skip

    # A send the receiving server refused for good; a delivery notice that only says "delayed".
    _replace_check("eo_step_runs", "status", "status in ('sent', 'failed', 'skipped', 'dry_run', 'written', 'bounced')")
    _replace_check("eo_inbound_events", "type", "type in ('reply', 'bounce', 'unsubscribe', 'auto_reply', 'deferred')")


def downgrade() -> None:
    _replace_check("eo_inbound_events", "type", "type in ('reply', 'bounce', 'unsubscribe', 'auto_reply')")
    op.execute(f"update {_qualified('eo_step_runs')} set status = 'failed' where status = 'bounced'")
    _replace_check("eo_step_runs", "status", "status in ('sent', 'failed', 'skipped', 'dry_run', 'written')")

    op.drop_constraint("eo_exclusions_source_check", "eo_exclusions", schema=T, type_="check")
    for col in ("sequence_id", "lead_id", "source"):
        op.drop_column("eo_exclusions", col, schema=T)
    op.execute(f"update {_qualified('eo_exclusions')} set reason = 'do_not_contact' where reason = 'unsubscribed'")
    _replace_check("eo_exclusions", "reason", "reason in ('current_client', 'past_client', 'do_not_contact', 'competitor', 'other')")

    op.drop_table("eo_bounces", schema=T)
    op.drop_constraint("eo_sender_accounts_tags_check", "eo_sender_accounts", schema=T, type_="check")
    op.drop_column("eo_sender_accounts", "tags", schema=T)

    for name in ("send_priority", "daily_limit", "gap", "unsubscribe_link", "unsubscribe_text"):
        op.drop_constraint(f"eo_sequences_{name}_check", "eo_sequences", schema=T, type_="check")
    for col in ("sender_ids", "sender_tags", "include_recipient_name", "unsubscribe_text", "unsubscribe_link", "max_gap_minutes",
                "min_gap_minutes", "daily_limit", "send_priority", "stop_company", "stop_on_unsubscribe", "stop_on_bounce", "stop_on_reply"):  # fmt: skip
        op.drop_column("eo_sequences", col, schema=T)
