# Research: Security and Team (Phase 7)

The user's decisions (2026-11-30):
- team changes are admins only;
- "sign out others" is immediate;
- API keys are read-only;
- webhook secrets go in Vault.

Code references are to the state at the start of Phase 7.

## R1. Sessions from the sign-in service

- **Source**: Supabase Auth keeps `auth.sessions` (`id, user_id, created_at, updated_at, refreshed_at, user_agent, ip,
  not_after`). Refresh tokens hang off it (`auth.refresh_tokens.session_id`, deleted with it). Access tokens carry a
  `session_id` claim.
- **List** (FR-001): `select … from auth.sessions where user_id = :me order by coalesce(refreshed_at, updated_at, created_at) desc`.
  "This device" is the row whose id equals the request token's `session_id`.
- **Sign out one or the others** (FR-002): delete the row(s) of `auth.sessions` where `user_id = :me` (and `id = :id`,
  or `id <> :current`). The refresh tokens go with them.
- **Immediate refusal** (FR-002, SC-001): `get_current_user` reads `session_id` from the verified token and checks
  `exists(select 1 from auth.sessions where id = :sid)` on every request. It's a primary-key lookup, about a
  millisecond, and deliberately not cached, because a per-process cache would let a signed-out token through on
  another worker. A token without `session_id` (older) skips the check and expires within its hour.
- **Considered**: GoTrue's `POST /logout?scope=others` only revokes refresh tokens. The access tokens stay valid until
  they expire, which is what the user ruled out.

## R2. Webhooks out

- **Tables**:
  - `eo_webhook_endpoints`: workspace, url, events, status, Vault secret id, created_by, timestamps.
  - `eo_webhook_deliveries`: endpoint, workspace, event, payload, status (pending, delivered, failed), attempts,
    next_try_at, last_code, last_error, timestamps.
- **Emit** (`services/webhooks_out.py` `emit(session, workspace_id, event, data)`): inserts one pending delivery per
  active endpoint subscribed to the event, in the caller's transaction. It never makes a network call (FR-008).
  - **Call sites**:
    - `read_inboxes` (reply, bounce, unsubscribe, auto_reply → out_of_office);
    - `inbox.set_tag` and the AI tagging path (interested);
    - the unsubscribe link route and `inbox.unsubscribe` (unsubscribe).
- **Deliver** (`deliver_due(session, now, post)`): pending rows due now, oldest first, up to 100 per pass.
  - **Request**: a POST of the JSON body with `X-Coldbrew-Signature: t=<unix>,v1=<hex HMAC-SHA256 of "<t>.<body>">`
    (the scheme `services/webhooks.verify` already checks for incoming webhooks), `X-Coldbrew-Event` and
    `X-Coldbrew-Delivery`, with a 10 s timeout.
  - **Outcome**: a 2xx is delivered. Otherwise the attempt count goes up and the next try is set to 1 m, 5 m, 30 m,
    2 h or 6 h later, until 6 attempts, then the delivery is failed.
- **Schedule**: a new Celery beat entry, `own-webhooks`, on the own-sending tick. The harness gets
  `tick hooks [--advance]`.
- **Vault**: `services/vault.py` gains the webhook prefix `coldbrew/webhook/{id}`, noting the user's approval
  (2026-11-30). The secret is `whsec_` plus 32 random bytes in base64url. It's returned only by create and rotate.
- **URL rule**: https only, and not localhost or a private address, unless `WEBHOOKS_ALLOW_HTTP` is set. The harness
  sets it, for its local receiver.

## R3. API keys

- **Table**: `eo_api_keys` (workspace, name, prefix = the first 8 characters, `key_hash` = sha256 hex, created_by,
  created_at, last_used_at, revoked_at).
- **Key**: `cbk_` plus 32 random bytes in base64url. It's shown once (FR-009, SC-004).
- **Access path**: external tools call the dashboard's own API proxy (`/api/v1/external/...`, which adds the server
  secret as for every call) with `Authorization: Bearer cbk_…`. The backend mounts an `external` router with
  `require_api_secret` and `require_api_key`, and never `get_current_user`. So a key can't reach any other route, and a
  person's token can't reach these.
- **Routes**: all GET (FR-010), reusing the services the dashboard uses, so the numbers are identical (SC-003):
  - `/external/campaigns`: campaign list with `analytics.campaign_totals`;
  - `/external/campaigns/{id}/analytics?range=`: `analytics.campaign_view`;
  - `/external/mailboxes`: senders with today's counts, plus `analytics.capacity`;
  - `/external/campaigns/{id}/leads`: email, status, stop_reason, next send.
  Any other method gets 405.
- **Rate**: 60 requests a minute per key, counted per API process in memory (documented). `last_used_at` is updated
  at most once a minute.

## R4. Team

- **Read for everyone**: `GET /team` lists the current workspace's members (name, email, role, status, last active).
  There's a new route for this, because `GET /users` is admin-only and lists everyone.
- **Changes**: the existing admin-only `POST /users` (it takes `workspace_ids`, so the person joins the current
  workspace in the same call), `PATCH /users/{id}` and `DELETE /users/{id}`. Their rules (no own role change, last
  admin kept) are unchanged. The dashboard's Team tab calls them.

## R5. Where it shows

- `app/config/settings` gains tabs: **Security** (everyone), **Team** (everyone; admin controls), **API** (admins)
  and **Webhooks** (admins).

## R6. Tests first, short runs

- **Harness backend**: `test_migration_0053.py`, `test_sessions.py`, `test_webhooks_out.py` (local receiver in the
  harness: `harness/hook_receiver.py`, an HTTP server on a free port that records requests and can fail the first
  N), `test_api_keys.py` and `test_team.py`.
- **Browser**: `security-team.spec.ts`.
- **Unit**: signing round-trip, the retry waits, the URL rule, the key format and hash.
- **Runs**: affected files while building, one full run at the end.

## Changed while building

- **Known limit: the response cache and sign-out.** The API's response cache (`response_cache.py`, 60 s per process,
  keyed by token) answers repeated GETs before any dependency runs.
  - In the process that handles the sign-out, the cache is cleared at once, so the signed-out device is refused on its
    next request.
  - With several API processes, a signed-out device can, for at most 60 seconds, re-read a page it had just loaded from
    another process's cache. It is reads only; any change or new page is refused.
  - The harness runs with the cache off. Closing this fully would mean checking the session in the cache middleware
    too: noted for go-live (point 4).
- **Tests first, partly**: the webhook routes and services were written before `test_webhooks_out.py` was run. Sessions,
  API keys and team tests were seen failing first.
- **The harness env**: `WEBHOOKS_ALLOW_HTTP=true` is added to `settings.build`. An existing `.state/harness.env` got
  the line by hand; the next `up` writes it.
- **The team list**: `GET /team` lists the workspace's members plus all admins (who open every workspace). The UI's
  changes send the current workspace in `workspaceIds`, so a role change never drops the membership.

## Measured

- **Whole harness** (T019, 2026-12-01, one run): backend 226 passed and 1 error, browser 46/46. Report:
  `e2e\.state\runs\2026-12-01T16-02-12`.
  - The error was at the setup of `test_inbox_answer.py::test_the_leads_answer_back_joins_the_same_conversation`. It
    was a Postgres deadlock between the per-test reset's `truncate` and an API request still in flight. The other table
    in the deadlock no longer existed, a table a migration test had dropped and recreated. It doesn't involve
    `auth.sessions`.
  - Rerunning that file alone: 10/10.
- **New tests**: migration 2/2, sessions 4/4, webhooks 4/4, API keys 4/4, team 3/3, browser 4/4, unit 15/15.
- **Unit**: the baseline plus the new tests pass. The only failures are the two known ones (env-only `test_background`,
  date-bound `test_apify_api`). `test_prospector` now leaves out `/external`, which takes a key, never a person's
  sign-in. `test_spintax`'s timing test passes when the machine is idle.
- **Frontend**: 23/23, `tsc` and `eslint` clean.
