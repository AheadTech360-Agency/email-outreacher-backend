# Data Model: Mailbox Panel (Phase 5)

No new tables or columns. Migration `0051_eo_mailbox_panel_index` adds one index. Everything else is read from what Phases 0–4 and warm-up already store.

## Read from (existing)

| Table | Used for | Key columns |
|---|---|---|
| `eo_sender_accounts` | header, limits, pool, status, last error | `id, workspace_id, from_email, from_name, provider, pool, status, last_checked_at, last_error, daily_limit, warmup_daily_target, warmup_started_at, tags` |
| `eo_sender_usage` | capacity today (what the limit counts) | `(sender_account_id, day)` key, `sent` |
| `eo_step_runs` | activity, outcomes, failed sends | `sender_account_id, enrollment_id, step_id, subsequence_id, status (sent/bounced/failed/skipped), message_id, ran_at, error` |
| `eo_inbound_events` | replies, out of office, bounces, unsubscribes | `enrollment_id, lead_id, type, in_reply_to, received_at` |
| `eo_conversations` | Interested (current tag) | `enrollment_id, tag` |
| `eo_exclusions` | unsubscribes recorded as exclusions | `lead_id, sequence_id, reason, created_at` |
| `eo_enrollments` | campaign, lead, the lead's mailbox, waiting leads | `sequence_id, lead_id, sender_account_id, status, next_run_at` |
| `eo_sequences`, `eo_sequence_steps` | campaign names and status, step 1 | `name, status`; `step_order` |
| `eo_leads` | lead name and email in the failures list | `first_name, last_name, email` |
| `eo_warmup_messages` | warm-up today, 7 days, failures and the 30-day chart | `from_account_id, to_account_id, status, sent_at, landed_in, rescued_from_spam, replied_at, error` |
| `eo_own_sending_settings` | workspace cap, sending paused, ramp | `workspace_daily_cap, sending_paused, warmup_start_per_day, warmup_ramp_per_day` |

## Derived (not stored)

- **Capacity (sending)**: `used` = usage today, `limit` = `daily_limit`, `left` = max(0, limit − used), or 0 when the mailbox status isn't `ok` or sending is paused. `full` = used ≥ limit.
- **Capacity summary**:
  - `connected` = sending-pool mailboxes with status `ok`; `total` = all sending-pool mailboxes.
  - `sentToday` = the sum of usage today over the sending pool.
  - `limit` = the sum of `daily_limit` over connected mailboxes.
  - `left` = the sum over connected of max(0, limit − used). When a workspace cap is set, `left` = min(that, max(0, cap − sentToday)).
  - `cap` = the workspace daily cap, or null.
- **Activity**: Sent per UTC day for 30 days (today included), plus today, yesterday, 7-day and 30-day sums. Sent means `sent` and `bounced` runs (Phase 4).
- **Outcomes (30 days)**: sent, bounced, contacted, firstContacts, replied, interested, outOfOffice, unsubscribed (research R2).
- **Failures**: count of `failed` runs in 30 days; the last 5 with time, campaign, lead and error.
- **Campaigns using it**: the campaigns with Sent from this mailbox in 30 days or with active enrollments on it. Each has its status, sent in 30 days, and waiting (active enrollments with a next send).
- **Warm-up**:
  - `targetToday`, `dailyTarget`, `daysLeft` (research R4), `sentToday`;
  - 7-day `received, inbox, spam, inboxRate, rescued, replied`;
  - `failures30d` with the latest error;
  - daily sent and received for 30 days;
  - `status` ∈ {`too_early`, `needs_review`, `ramping`, `ready`}.

## Migration 0051

- Upgrade: `create index if not exists eo_step_runs_sender_ran_idx on outreach.eo_step_runs (sender_account_id, ran_at)`.
- Downgrade: drop it (`if_exists`).
- No data changes.
