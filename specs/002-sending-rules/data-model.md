# Data Model: Sending Rules (Phase 1)

**Feature**: `002-sending-rules` · **Date**: 2026-11-25 · One migration: **`0046_eo_sending_rules`** (schema from
`models.TABLE_SCHEMA` / `OUTREACH_SCHEMA`, so it runs on both the shared and the own database).

## 1. `eo_sequences` (campaigns): new columns

| Column | Type | Server default (existing rows) | API create default | Rule |
|---|---|---|---|---|
| `stop_on_reply` | bool | true | true | FR-001 |
| `stop_on_bounce` | bool | true | true | FR-001 |
| `stop_on_unsubscribe` | bool | true | true | FR-001 |
| `stop_company` | bool | **false** | **true** | FR-002, FR-004 |
| `send_priority` | text `followups`\|`new_first` | `followups` | `followups` | FR-018 |
| `daily_limit` | int null, 1–10000 | null (none) | null | FR-020 |
| `min_gap_minutes`, `max_gap_minutes` | int null, 1–240, min ≤ max | null (workspace's) | null | FR-022 |
| `unsubscribe_link` | text `off`\|`all`\|`first` | **`off`** | **`all`** | FR-012, FR-017 |
| `unsubscribe_text` | text, 1–60 chars | `Unsubscribe` | `Unsubscribe` | FR-012 |
| `include_recipient_name` | bool | false | false | FR-032 |
| `sender_tags` | text[] | `{}` | `{}` | FR-026 |
| `sender_ids` | uuid[] | `{}` | `{}` | FR-026 |

`schedule` JSON gains an optional `hours` key (research R2):

```json
{"timezone": "America/Chicago",
 "hours": {"1": {"start": "08:00", "end": "18:00"}, "2": {"start": "08:00", "end": "18:00"}, "6": {"start": "10:00", "end": "14:00"}}}
```

Days 1–7 = Monday–Sunday; a day not in `hours` is off; `start < end`; at least one day on. An old-shape schedule
(`start`, `end`, `days`) reads as the same window on each of its days (no row rewrite).

## 2. `eo_sender_accounts` (mailboxes): new column

| Column | Type | Default | Rule |
|---|---|---|---|
| `tags` | text[] | `{}` | lower-case, trimmed, ≤ 10 per mailbox, each 1–32 chars of `[a-z0-9 _-]` (FR-025) |

## 3. `eo_bounces` (new): the bounce list

| Column | Type | Notes |
|---|---|---|
| `id` | uuid pk | |
| `key_type` | text `email`\|`domain` | |
| `key_value` | text | lower-case |
| `source` | text `send_refused`\|`delivery_notice`\|`manual` | |
| `detail` | text | the server's answer, e.g. `550 5.1.1 user unknown` |
| `sequence_id` | uuid null → `eo_sequences` on delete set null | the campaign it happened in |
| `lead_id` | uuid null → `eo_leads` on delete set null | |
| `added_by` | uuid null → `eo_users` on delete set null | manual entries |
| `created_at` | timestamptz | |

Unique `(key_type, key_value)`. Global (no `workspace_id`): an undeliverable address is undeliverable for everyone,
like the do-not-contact list.

## 4. `eo_exclusions` (the do-not-contact list = blacklist): changes

- `reason` check gains `unsubscribed`.
- New nullable columns: `source` text (`unsubscribe_link` | `reply_classification` | `manual`), `lead_id` uuid,
  `sequence_id` uuid (both on delete set null). Existing rows: all null (shown as "added by hand" when `added_by` is
  set, else "—").

## 5. `eo_step_runs`: status value

- Status check gains `bounced` (a send the receiving server refused permanently).

## 6. `eo_inbound_events`: type value and synthetic events

- Type check gains `deferred` (a 4.x.x delivery notice; stops nothing).
- Bounces at send time and link unsubscribes are recorded as events too, with a synthetic `message_id`
  (`<bounce-{step_run_id}@coldbrew.local>`, `<unsubscribe-{enrollment_id}@coldbrew.local>`) and `folder` `send` / `link`,
  so the existing unique key `(sender_account_id, message_id)` makes them idempotent and the trigger applies the rules.

## 7. `eo_enrollments`: stop reasons

`stop_reason` values in use after this feature: `replied`, `bounced`, `unsubscribed`, `company_replied` (new),
`do_not_contact`, `bounce_list` (new: stopped at send time because the address is on the bounce list), `failed`.

## 8. Trigger `eo_stop_enrollments_on_inbound` (replaced)

```sql
update {S}.eo_enrollments e
   set status = 'stopped', stop_reason = case new.type when 'reply' then 'replied' when 'bounce' then 'bounced'
                                                       else 'unsubscribed' end,
       next_run_at = null, updated_at = now()
  from {S}.eo_sequences s
 where s.id = e.sequence_id and e.lead_id = new.lead_id and e.status in ('active', 'paused')
   and ((new.type = 'reply' and s.stop_on_reply) or (new.type = 'bounce' and s.stop_on_bounce)
        or (new.type = 'unsubscribe' and s.stop_on_unsubscribe));
```

Downgrade restores the 0036 function body.

## 9. State transitions (enrollment)

```text
active ──send──▶ active / completed
active ──reply (campaign stop_on_reply)──▶ stopped(replied)
active ──colleague replied (campaign stop_company)──▶ stopped(company_replied)
active ──bounce (stop_on_bounce)──▶ stopped(bounced)          [address → eo_bounces regardless]
active ──unsubscribe (stop_on_unsubscribe)──▶ stopped(unsubscribed) [address → eo_exclusions regardless]
active ──pre-send: on bounce list──▶ stopped(bounce_list)
active ──pre-send: on do-not-contact──▶ stopped(do_not_contact)
active ──5xx at send──▶ step run `bounced` + bounce event (above)
active ──4xx at send──▶ step run `failed`, retried (3 tries → stopped(failed)), as today
```

## 10. Derived (not stored)

- **Company domain** of a lead (research R5).
- **Campaign mailboxes** = connected sending mailboxes matching `sender_tags`/`sender_ids`, or all (R10).
- **Capacity** shown in settings: per mailbox per day = minutes the campaign's hours are open ÷ average delay
  ((min+max)/2), capped by each mailbox's daily limit; campaign total = Σ over its mailboxes, shown next to
  `daily_limit`.
- **Attention items** (R11).
