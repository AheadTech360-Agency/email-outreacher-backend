"""Stop rules per campaign (specs/002-sending-rules US1): a reply, bounce or unsubscribe stops a lead's enrollment only
where that enrollment's own campaign says it should (eo_sequences.stop_on_reply / stop_on_bounce / stop_on_unsubscribe,
migration 0046). Every campaign made before 0046 has all three on, so it behaves exactly as with 0036's trigger.

Revision ID: 0047
Revises: 0046
Create Date: 2026-11-25 23:45:00.000000

Still in the same transaction that records the event, so nothing more can be scheduled for a stopped lead whatever the
scheduler is doing. Stopping the rest of a company is done after the reply is recorded (services/own_sending.py),
because deciding what a company is needs the free-mail list (services/own_rules.py).
"""

from alembic import op

from models import OUTREACH_SCHEMA

revision = "0047"
down_revision = "0046"
branch_labels = None
depends_on = None

S = OUTREACH_SCHEMA


def upgrade() -> None:
    op.execute(f"""
        create or replace function "{S}".eo_stop_enrollments_on_inbound() returns trigger
        language plpgsql set search_path = '' as $$
        begin
          if new.lead_id is not null and new.type in ('reply', 'bounce', 'unsubscribe') then
            update "{S}".eo_enrollments e
               set status = 'stopped',
                   stop_reason = case new.type when 'reply' then 'replied' when 'bounce' then 'bounced' else 'unsubscribed' end,
                   next_run_at = null,
                   updated_at = now()
              from "{S}".eo_sequences s
             where s.id = e.sequence_id
               and e.lead_id = new.lead_id
               and e.status in ('active', 'paused')
               and ((new.type = 'reply' and s.stop_on_reply)
                    or (new.type = 'bounce' and s.stop_on_bounce)
                    or (new.type = 'unsubscribe' and s.stop_on_unsubscribe));
          end if;
          return new;
        end $$;
    """)


def downgrade() -> None:
    # 0036's body: every active or paused enrollment of the lead, in every campaign.
    op.execute(f"""
        create or replace function "{S}".eo_stop_enrollments_on_inbound() returns trigger
        language plpgsql set search_path = '' as $$
        begin
          if new.lead_id is not null and new.type in ('reply', 'bounce', 'unsubscribe') then
            update "{S}".eo_enrollments
               set status = 'stopped',
                   stop_reason = case new.type when 'reply' then 'replied' when 'bounce' then 'bounced' else 'unsubscribed' end,
                   next_run_at = null,
                   updated_at = now()
             where lead_id = new.lead_id and status in ('active', 'paused');
          end if;
          return new;
        end $$;
    """)
