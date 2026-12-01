# Data Model: Master Inbox and Reply Tags (Phase 2)

**Migration**: `0048_eo_master_inbox` (after `0047_eo_stop_rules_trigger`).

All new tables and columns are created in `models.TABLE_SCHEMA` / `OUTREACH_SCHEMA`, like 0046/0047. Production runs with `DB_SCHEMA=public` and the harness with `outreach`.

Reversible: the downgrade drops the new tables and columns, maps `source='master_inbox'` exclusions to `'manual'`, then restores the old check.

## Changed: `eo_inbound_events` (one received message)

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `body` | text | yes | NULL | What the lead wrote, plain text (HTML-only mail converted). **NULL = full text not kept** (rows before 0048). |
| `quoted` | text | yes | NULL | The quoted earlier email under it. |
| `has_attachments` | boolean | no | false | Attachments are never stored; the thread says "attachments not shown". |
| `truncated` | boolean | no | false | `body` + `quoted` were cut at 100 kB total (FR-004). |

New index: `eo_inbound_events_enrollment_idx` on `enrollment_id` (the list and the thread find a conversation's
answers by enrollment).

Unchanged: `type`, `snippet`, `subject`, the unique (`sender_account_id`, `message_id`) and the stop trigger (0047). `classify` still produces `snippet` exactly as before.

## New: `eo_conversations` (a lead in a campaign, as the inbox sees it)

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | uuid | no | gen | PK |
| `workspace_id` | uuid | no | | FK workspaces; every query filters on it (FR-003) |
| `enrollment_id` | uuid | no | | FK `eo_enrollments` ON DELETE CASCADE, **unique** |
| `lead_id` | uuid | no | | FK `eo_leads` ON DELETE CASCADE (denormalised for search) |
| `sequence_id` | uuid | no | | FK `eo_sequences` ON DELETE CASCADE (campaign filter) |
| `tag` | text | yes | NULL | check in (`interested`, `not_interested`, `neutral`, `unsubscribe`, `out_of_office`); NULL = no answer yet / bounce only |
| `tag_source` | text | yes | NULL | check in (`auto`, `person`); `person` is never overwritten automatically (FR-012) |
| `tag_event_id` | uuid | yes | NULL | FK `eo_inbound_events` ON DELETE SET NULL: the event the automatic tag came from (guards stale AI results) |
| `tag_set_by` | uuid | yes | NULL | user ref, when `tag_source='person'` |
| `tag_set_at` | timestamptz | yes | NULL | |
| `read_at` | timestamptz | yes | NULL | NULL = unread; shared by the workspace |
| `archived_at` | timestamptz | yes | NULL | NULL = not archived |
| `handled_at` | timestamptz | yes | NULL | Last answer or archive time |
| `last_message_at` | timestamptz | no | | Latest message in or out: sort key |
| `last_inbound_at` | timestamptz | yes | NULL | Latest received message |
| `last_reply_at` | timestamptz | yes | NULL | Latest `reply` event (Smart) |
| `created_at`, `updated_at` | timestamptz | no | now() | |

Indexes:

- `(workspace_id, last_message_at DESC)`
- `(workspace_id, tag)`
- unique `(enrollment_id)`

### Derived, not stored

- **Messages** are the `eo_step_runs` with status `sent` for the enrollment, the `eo_inbound_events` with `enrollment_id` and type ≠ `deferred`, and the `eo_inbox_messages`. They are merged oldest first.
- **Message count** is the size of that union.
- **Smart** is `last_reply_at IS NOT NULL AND archived_at IS NULL AND coalesce(tag,'') NOT IN ('out_of_office','unsubscribe') AND (handled_at IS NULL OR handled_at < last_reply_at)`.
- **Mailbox** is `eo_enrollments.sender_account_id`. When it is NULL, the mailbox is gone.
- **Lead status** comes from `eo_enrollments.status` and `stop_reason`, e.g. "Stopped: replied".

### State changes

| Event | Writes |
|---|---|
| Reader records a new `reply` | upsert row. `last_message_at`, `last_inbound_at` and `last_reply_at` are set to `received_at` (only when later). `read_at` and `archived_at` are cleared. If `tag_source` is not `person`, set `tag='neutral'`, `tag_source='auto'` and `tag_event_id=event`. |
| Reader records `auto_reply` / `unsubscribe` | same, without `last_reply_at`. The auto tag is `out_of_office` / `unsubscribe` (if not `person`). |
| Reader records `bounce` | upsert. Times are set and unread/unarchive applied; the tag is unchanged. |
| AI result | `UPDATE … SET tag=:t WHERE id=:c AND tag_source='auto' AND tag_event_id=:e` |
| Person sets tag | `tag`, `tag_source='person'`, `tag_set_by`, `tag_set_at` |
| Answer sent | insert `eo_inbox_messages`. `handled_at`, `read_at` and `last_message_at` are set to now. |
| Forward sent | insert `eo_inbox_messages`. `last_message_at` is unchanged; a forward isn't part of the lead thread. |
| Mark read / unread | `read_at = now` / NULL |
| Archive / unarchive | `archived_at = now` and `handled_at = now` / `archived_at = NULL` |
| Unsubscribe | exclusion added (`master_inbox`). Lead's active/paused enrollments are stopped (`unsubscribed`). `tag='unsubscribe'`, `tag_source='person'`. |
| Remove from blacklist | delete the `eo_exclusions` email rows for the lead's address; the conversation is unchanged |

### Backfill in 0048

One row is created per enrollment with events of type `reply`, `auto_reply`, `unsubscribe` or `bounce`:

- Times come from the events.
- The tag comes from the latest such event: `reply` → `neutral`, `auto_reply` → `out_of_office`, `unsubscribe` → `unsubscribe`, `bounce` → NULL. `tag_source` is `auto` when a tag is set.
- `read_at` is set to the migration time.

No AI calls are made.

## New: `eo_inbox_messages` (what people send from the inbox)

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | uuid | no | gen | PK |
| `workspace_id` | uuid | no | | |
| `conversation_id` | uuid | no | | FK `eo_conversations` ON DELETE CASCADE, indexed |
| `kind` | text | no | | check in (`answer`, `forward`) |
| `sender_account_id` | uuid | yes | | FK `eo_sender_accounts` ON DELETE SET NULL |
| `sent_by` | uuid | yes | | user ref (who pressed Send) |
| `from_email` | text | no | | copied at send time |
| `to_email` | text | no | | lead's address (answer) or target (forward) |
| `subject` | text | no | '' | |
| `body` | text | no | '' | exactly what was sent, signature included |
| `note` | text | no | '' | the forward's note |
| `message_id` | text | no | | indexed: `_match` finds the conversation when the lead replies to an answer |
| `in_reply_to` | text | yes | NULL | |
| `refs` | text | yes | NULL | the References header, space-separated (`references` is an SQL reserved word) |
| `source_event_id` | uuid | yes | NULL | forward of a received message (FK inbound, SET NULL) |
| `source_run_id` | uuid | yes | NULL | forward of a sent step (FK step runs, SET NULL) |
| `source_message_id` | uuid | yes | NULL | forward of an inbox message (self FK, SET NULL) |
| `listed` | boolean | no | false | forward target was on the do-not-contact list (noted) |
| `sent_at` | timestamptz | no | now() | |

Failed sends are **not** stored: the person sees the reason, and their text stays in the answer box (FR-009).

## Changed: `eo_exclusions`

- The `source` check is widened to (`unsubscribe_link`, `reply_classification`, `manual`, `master_inbox`). `models.EXCLUSION_SOURCES` gains `master_inbox`.
- The label "Master Inbox" is added where sources are shown (`components/config/lists.tsx`).

## Unchanged, read only

- `eo_step_runs`: the sent text.
- `eo_sender_usage`: answers and forwards add 1 each.
- `eo_personas.signature`.
- `eo_warmup_messages`: the All view's warm-up section.
- `eo_bounces`: checked before answering.
- `eo_provider_calls`: gets rows with `action='Tag replies'`.

## Validation rules (from the spec)

- Tags are only one of the five; a PUT with anything else gets 422.
- An answer body must not be empty after trimming and is at most 20,000 characters. A forward `to` must be one valid address; its note is at most 2,000 characters.
- The answer's mailbox must be the enrollment's mailbox; no override parameter exists.
- Received text over 100 kB is cut and `truncated` is set; the cut text is not stored.
