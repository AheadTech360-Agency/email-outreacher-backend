# Data Model: Sequence Variety and Follow-up Branches (Phase 3)

**Migration**: `0049_eo_sequence_variants` (after `0048_eo_master_inbox`). New tables and columns go in `models.TABLE_SCHEMA` / `OUTREACH_SCHEMA`, as in 0046–0048.

The migration is reversible. The downgrade drops the new tables and columns; step runs keep their sent text.

Existing rows need no backfill. Existing steps have no variant rows, existing runs have no variant, and no subsequences exist, so every existing campaign sends exactly as before (FR-021).

## Changed: `eo_sequence_steps`

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `split` | text | no | `'equal'` | check in (`equal`, `percent`); only read when the step has variant rows |

While a step has variant rows, its `subject`/`body` mirror variant A (R2).

## New: `eo_step_variants`

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | uuid | no | gen | PK |
| `step_id` | uuid | no | | FK `eo_sequence_steps` ON DELETE CASCADE |
| `letter` | text | no | | check in (`A`…`E`); unique (`step_id`, `letter`) |
| `subject` | text | no | `''` | spintax and variables allowed |
| `body` | text | no | | spintax and variables allowed |
| `weight` | smallint | no | 1 | 1–100; percent split: the percentages (sum 100 across the step); equal: 1 |
| `paused` | boolean | no | false | no new leads (FR-007) |
| `created_at`, `updated_at` | timestamptz | no | now() | |

**Rules:**
- A step has either zero rows (plain step) or 2–5 rows.
- At least one row must be unpaused (FR-011).
- A row with a `sent` step run can't be deleted (FR-010).

## Changed: `eo_step_runs`

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `variant_id` | uuid | yes | NULL | FK `eo_step_variants` ON DELETE SET NULL |
| `variant` | text | yes | NULL | the letter, kept for analytics (Phase 4) |
| `subsequence_id` | uuid | yes | NULL | FK `eo_subsequences` ON DELETE SET NULL; set means `step_id` is NULL |
| `subsequence_step` | smallint | yes | NULL | the subsequence email's order (1–5) |

New index: `(step_id, variant_id)`, used to count assignments for the split.

**Variant assignment** is the `variant_id` of the lead's earliest run of that step with one (sticky, FR-008).

## New: `eo_subsequences`

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | uuid | no | gen | PK |
| `workspace_id` | uuid | no | | |
| `sequence_id` | uuid | no | | FK `eo_sequences` ON DELETE CASCADE; email campaigns only |
| `name` | text | no | | 1–80 chars; unique per campaign |
| `trigger` | text | no | | check in (`tag`, `no_reply`, `phrase`) |
| `tag` | text | yes | NULL | for `tag`: check in (`interested`, `not_interested`, `neutral`, `out_of_office`) |
| `ai_tags` | boolean | no | false | for `tag`: also start on an automatic (AI) tag (FR-019, option C) |
| `phrase` | text | yes | NULL | for `phrase`: 2–100 chars |
| `continue_on_reply` | boolean | no | false | FR-016 |
| `status` | text | no | `'active'` | check in (`active`, `paused`) |
| `position` | smallint | no | | display order |
| `created_at`, `updated_at` | timestamptz | no | now() | |

There are at most 10 per campaign (FR-012). A check enforces that `tag` is set only for the tag trigger and `phrase` only for the phrase trigger.

## New: `eo_subsequence_steps`

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | uuid | no | gen | PK |
| `subsequence_id` | uuid | no | | FK ON DELETE CASCADE |
| `step_order` | smallint | no | | 1–5; unique (`subsequence_id`, `step_order`) |
| `delay_days` | smallint | no | 0 | 0–90. Step 1: from the trigger (for `no_reply`, from the campaign's last email). Later steps: from the previous email |
| `body` | text | no | | spintax and variables; the subject is always `Re: <thread subject>` |

## New: `eo_subsequence_runs`

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | uuid | no | gen | PK |
| `workspace_id` | uuid | no | | |
| `subsequence_id` | uuid | no | | FK ON DELETE CASCADE |
| `enrollment_id` | uuid | no | | FK `eo_enrollments` ON DELETE CASCADE; **unique (`subsequence_id`, `enrollment_id`)** (FR-015) |
| `lead_id` | uuid | no | | |
| `trigger_event_id` | uuid | yes | NULL | FK `eo_inbound_events` ON DELETE SET NULL: the reply that started it (never stops it) |
| `status` | text | no | `'active'` | check in (`active`, `completed`, `stopped`) |
| `stop_reason` | text | yes | NULL | `replied`, `unsubscribed`, `bounced`, `do_not_contact`, `bounce_list`, `mailbox_removed`, `failed` |
| `next_step_order` | smallint | no | 1 | |
| `next_run_at` | timestamptz | yes | NULL | |
| `started_at` | timestamptz | no | | |
| `updated_at` | timestamptz | no | now() | |

Index: `(status, next_run_at)`, used to pick due runs.

### Run state changes

| Event | Writes |
|---|---|
| Trigger (tag, phrase, no reply) | insert the run, `ON CONFLICT DO NOTHING`, with `next_run_at = trigger time + step 1 delay` |
| Email sent | a `StepRun` (subsequence columns set); `next_step_order` + 1, `next_run_at = now + next delay`, or `completed` |
| Stop condition at send time (R3 step 3) | `stopped` + `stop_reason`; nothing sent |
| Campaign or subsequence paused, mailbox paused or full, outside the window | no change; checked again next tick |
| Send failure | `StepRun` failed; retried after an hour, `stopped`/`failed` after 3 failures (as campaign steps) |

## Unchanged

These are read only:
- `eo_conversations` (tags) and `eo_inbound_events` (triggers, stop events).
- `eo_exclusions`, `eo_bounces` and `eo_sender_usage` (counted as today).
- The 0047 stop trigger: it stops enrollments, never subsequence runs.
