# Data Model: Warm While Sending (Phase 6)

## Changed

| Table | Change |
|---|---|
| `eo_sender_accounts` | `warm_while_sending boolean not null default false` (migration 0052). Every existing row is off. |

The fields this reuses:
- `warmup_daily_target` is the switched-on mailbox's warm-up target.
- `warmup_started_at` is its ramp start. It's set when the switch first turns on and is empty.

## Unchanged, now also for switched-on sending mailboxes

- `eo_warmup_messages`: warm-up mail from and to the mailbox.
- `eo_sender_usage`: still campaign-side only. Warm-up never writes it.

## Derived

- **Takes part in warm-up**: `status = 'ok'` and (`pool = 'warming'` or (`pool = 'sending'` and `warm_while_sending`)).
- **Capacity (switched-on sending mailbox)**:
  - Campaigns: `used` of `limit` (Phase 5).
  - Warm-up: `sent` (today's sent and dry-run warm-up mail) of `target` (`target_today`).
  - Total: `used + sent` of `limit + target`.
- **Summary warm-up part**: the sum of today's warm-up sent, and the sum of `target_today`, over connected switched-on
  sending mailboxes.
