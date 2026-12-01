# Implementation Plan: Go-Live Runbook (Phase 8)

**Branch**: `009-go-live` | **Date**: 2026-12-01 | **Spec**: [spec.md](spec.md)

## Summary

Two deliverables, nothing switched on:

1. **`email-outreacher-backend-master/scripts/golive_check.py`**: a read-only production check. It reads settings and
   queries the database, Vault and Redis. It prints PASS, WARN or FAIL per check (no secret values) and exits 1 on any
   FAIL.
2. **`specs/009-go-live/runbook.md`**: the ordered go-live checklist. Each step has its success sign and its recovery,
   plus the kill switch and rollback. The backend `README.md` links to it.

## Technical Context

- **Language**: Python 3.14 (the check), reusing the backend's `config.get_settings`, `database.get_engine`, Alembic's
  script directory and `redis`. No new packages.
- **Testing**: `e2e/backend/test_golive_check.py` runs the check against the harness with harness settings. It asserts:
  - the named checks are present;
  - `WEBHOOKS_ALLOW_HTTP` is FAIL (the harness allows it);
  - the migration and session checks are PASS;
  - no secret value from the settings appears in the output;
  - the exit code is 1, because of that FAIL.

  A unit test covers the no-secrets redaction.

## Checks (FR-003)

| # | Check | FAIL when | WARN when |
|---|---|---|---|
| 1 | Required settings | any of DATABASE_URL, SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY, SUPABASE_JWKS_URL, API_SECRET, AUTHORIZED_URLS is empty | |
| 1b | Unsubscribe key | | UNSUBSCRIBE_SECRET is empty (derived from API_SECRET) |
| 2 | ENVIRONMENT | | not "production" |
| 3 | Dashboard links | APP_URL or any AUTHORIZED_URLS isn't https | |
| 4 | Migrations | the database revision isn't the code's head | |
| 5 | Sessions readable | `select 1 from auth.sessions limit 1` is refused | |
| 6 | Vault | `vault.decrypted_secrets` isn't reachable | |
| 7 | Broker | Redis (CELERY_BROKER_URL or REDIS_URL) doesn't answer PING | |
| 8 | Webhooks over http | WEBHOOKS_ALLOW_HTTP is on | |
| 9 | Response cache vs sign-out | | RESPONSE_CACHE_SECONDS > 0 (a signed-out device can re-read cached pages up to that long on other API processes) |
| 10 | Reply tagging | | ANTHROPIC_API_KEY is empty (replies stay Neutral) |
| 11 | Live switches | | OWN_SENDING_LIVE or OWN_WARMUP_LIVE is off (dry run); reported either way |
| 12 | Mailboxes | | a workspace with active campaigns has no connected sending mailbox |
| 13 | Tick | | OWN_SENDING_TICK_SECONDS < 120 |

## Constitution Check

All pass:
- read-only;
- no secret printed (G7);
- nothing switched on (the user's decision);
- no new packages;
- no commits or pushes.

## Structure

```text
email-outreacher-backend-master/scripts/golive_check.py   # new
email-outreacher-backend-master/README.md                 # link to the runbook
specs/009-go-live/runbook.md                              # new
e2e/backend/test_golive_check.py                          # new
```
