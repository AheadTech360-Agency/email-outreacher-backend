"""Master Inbox (specs/003-master-inbox): the full text of each answer, one conversation per lead in a campaign with
its tag, read, archived and handled state, what people send from the inbox (answers and forwards), and "Master Inbox"
as a do-not-contact source.

Revision ID: 0049
Revises: 0048
Create Date: 2026-11-26 12:00:00.000000

Only our eo_ tables. Existing answers keep only their snippet (body stays NULL: "full text wasn't kept"). Existing
answered enrollments get a conversation with the tag their latest answer implies (reply -> Neutral, auto-reply -> Out of
office, unsubscribe -> Unsubscribe), marked read; no AI is called for them. The schema is the one this database uses
(models.TABLE_SCHEMA).
"""

import sqlalchemy as sa
from alembic import op

from models import OUTREACH_SCHEMA, TABLE_SCHEMA

revision = "0049"
down_revision = "0048"
branch_labels = None
depends_on = None

T = TABLE_SCHEMA
TAGS = "('interested', 'not_interested', 'neutral', 'unsubscribe', 'out_of_office')"


def _qualified(table: str) -> str:
    return f'"{OUTREACH_SCHEMA}"."{table}"'


def _fk(table: str) -> str:
    return f"{OUTREACH_SCHEMA}.{table}.id"


def _replace_check(table: str, column: str, expression: str) -> None:
    """Drop every check constraint on `table` that checks `column`, then add `expression` as `<table>_<column>_check`
    (as 0047: constraint names differ between databases)."""
    bind = op.get_bind()
    names = bind.execute(sa.text(
        "select conname from pg_constraint where conrelid = cast(:t as regclass) and contype = 'c' "
        "and pg_get_constraintdef(oid) ~ :col"
    ), {"t": _qualified(table), "col": rf"\m{column}\M"}).scalars().all()  # fmt: skip
    for name in names:
        op.execute(f'alter table {_qualified(table)} drop constraint "{name}"')
    op.execute(f'alter table {_qualified(table)} add constraint "{table}_{column}_check" check ({expression})')


def upgrade() -> None:
    # The full text of each answer (data-model: eo_inbound_events). NULL body: not kept (recorded before 0049).
    op.add_column("eo_inbound_events", sa.Column("body", sa.Text(), nullable=True), schema=T)
    op.add_column("eo_inbound_events", sa.Column("quoted", sa.Text(), nullable=True), schema=T)
    op.add_column("eo_inbound_events", sa.Column("has_attachments", sa.Boolean(), server_default=sa.false(), nullable=False), schema=T)
    op.add_column("eo_inbound_events", sa.Column("truncated", sa.Boolean(), server_default=sa.false(), nullable=False), schema=T)
    # The inbox finds a conversation's answers by enrollment (list and thread).
    op.create_index("eo_inbound_events_enrollment_idx", "eo_inbound_events", ["enrollment_id"], schema=T)

    op.create_table(
        "eo_conversations",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("workspace_id", sa.Uuid(), sa.ForeignKey(_fk("eo_workspaces"), ondelete="CASCADE"), nullable=False),
        sa.Column("enrollment_id", sa.Uuid(), sa.ForeignKey(_fk("eo_enrollments"), ondelete="CASCADE"), nullable=False),
        sa.Column("lead_id", sa.Uuid(), sa.ForeignKey(_fk("eo_leads"), ondelete="CASCADE"), nullable=False),
        sa.Column("sequence_id", sa.Uuid(), sa.ForeignKey(_fk("eo_sequences"), ondelete="CASCADE"), nullable=False),
        sa.Column("tag", sa.Text(), nullable=True),
        sa.Column("tag_source", sa.Text(), nullable=True),
        sa.Column("tag_event_id", sa.Uuid(), sa.ForeignKey(_fk("eo_inbound_events"), ondelete="SET NULL"), nullable=True),
        sa.Column("tag_set_by", sa.Uuid(), sa.ForeignKey(_fk("eo_users"), ondelete="SET NULL"), nullable=True),
        sa.Column("tag_set_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("handled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_message_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_inbound_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_reply_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(f"tag is null or tag in {TAGS}", name="eo_conversations_tag_check"),
        sa.CheckConstraint("tag_source is null or tag_source in ('auto', 'person')", name="eo_conversations_tag_source_check"),
        sa.UniqueConstraint("enrollment_id", name="eo_conversations_enrollment_key"),
        schema=T,
    )
    op.create_index("eo_conversations_workspace_last_idx", "eo_conversations", ["workspace_id", sa.text("last_message_at desc")], schema=T)
    op.create_index("eo_conversations_workspace_tag_idx", "eo_conversations", ["workspace_id", "tag"], schema=T)

    op.create_table(
        "eo_inbox_messages",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("workspace_id", sa.Uuid(), sa.ForeignKey(_fk("eo_workspaces"), ondelete="CASCADE"), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), sa.ForeignKey(_fk("eo_conversations"), ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("sender_account_id", sa.Uuid(), sa.ForeignKey(_fk("eo_sender_accounts"), ondelete="SET NULL"), nullable=True),
        sa.Column("sent_by", sa.Uuid(), sa.ForeignKey(_fk("eo_users"), ondelete="SET NULL"), nullable=True),
        sa.Column("from_email", sa.Text(), nullable=False),
        sa.Column("to_email", sa.Text(), nullable=False),
        sa.Column("subject", sa.Text(), server_default="", nullable=False),
        sa.Column("body", sa.Text(), server_default="", nullable=False),
        sa.Column("note", sa.Text(), server_default="", nullable=False),
        sa.Column("message_id", sa.Text(), nullable=False),
        sa.Column("in_reply_to", sa.Text(), nullable=True),
        sa.Column("refs", sa.Text(), nullable=True),  # the References header, space-separated
        sa.Column("source_event_id", sa.Uuid(), sa.ForeignKey(_fk("eo_inbound_events"), ondelete="SET NULL"), nullable=True),
        sa.Column("source_run_id", sa.Uuid(), sa.ForeignKey(_fk("eo_step_runs"), ondelete="SET NULL"), nullable=True),
        sa.Column("source_message_id", sa.Uuid(), sa.ForeignKey(_fk("eo_inbox_messages"), ondelete="SET NULL"), nullable=True),
        sa.Column("listed", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("kind in ('answer', 'forward')", name="eo_inbox_messages_kind_check"),
        schema=T,
    )
    op.create_index("eo_inbox_messages_conversation_idx", "eo_inbox_messages", ["conversation_id"], schema=T)
    op.create_index("eo_inbox_messages_message_id_idx", "eo_inbox_messages", ["message_id"], schema=T)

    # "Master Inbox" as where a do-not-contact entry came from (FR-015).
    _replace_check("eo_exclusions", "source",
                   "source is null or source in ('unsubscribe_link', 'reply_classification', 'manual', 'master_inbox')")  # fmt: skip

    # Conversations for answers recorded before this feature: the tag from the latest taggable answer, read, no AI.
    events, runs, conversations = _qualified("eo_inbound_events"), _qualified("eo_step_runs"), _qualified("eo_conversations")
    enrollments = _qualified("eo_enrollments")
    op.execute(f"""
        with answered as (
            select ev.enrollment_id, max(ev.received_at) as last_inbound_at,
                   max(ev.received_at) filter (where ev.type = 'reply') as last_reply_at
            from {events} ev
            where ev.enrollment_id is not null and ev.type in ('reply', 'auto_reply', 'unsubscribe', 'bounce')
            group by ev.enrollment_id
        ), tagged as (
            select distinct on (ev.enrollment_id) ev.enrollment_id, ev.id as event_id,
                   case ev.type when 'reply' then 'neutral' when 'auto_reply' then 'out_of_office' else 'unsubscribe' end as tag
            from {events} ev
            where ev.enrollment_id is not null and ev.type in ('reply', 'auto_reply', 'unsubscribe')
            order by ev.enrollment_id, ev.received_at desc
        ), sent as (
            select r.enrollment_id, max(r.ran_at) as last_sent_at from {runs} r where r.status = 'sent' group by r.enrollment_id
        )
        insert into {conversations} (workspace_id, enrollment_id, lead_id, sequence_id, tag, tag_source, tag_event_id, read_at,
                                     last_message_at, last_inbound_at, last_reply_at)
        select e.workspace_id, e.id, e.lead_id, e.sequence_id, t.tag, case when t.tag is null then null else 'auto' end, t.event_id,
               now(), greatest(a.last_inbound_at, s.last_sent_at), a.last_inbound_at, a.last_reply_at
        from answered a
        join {enrollments} e on e.id = a.enrollment_id
        left join tagged t on t.enrollment_id = a.enrollment_id
        left join sent s on s.enrollment_id = a.enrollment_id
        on conflict (enrollment_id) do nothing
    """)  # fmt: skip


def downgrade() -> None:
    op.execute(f"update {_qualified('eo_exclusions')} set source = 'manual' where source = 'master_inbox'")
    _replace_check("eo_exclusions", "source", "source is null or source in ('unsubscribe_link', 'reply_classification', 'manual')")
    op.drop_table("eo_inbox_messages", schema=T)
    op.drop_table("eo_conversations", schema=T)
    op.drop_index("eo_inbound_events_enrollment_idx", "eo_inbound_events", schema=T, if_exists=True)
    for col in ("truncated", "has_attachments", "quoted", "body"):
        op.drop_column("eo_inbound_events", col, schema=T)
