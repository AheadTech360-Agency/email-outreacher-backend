# Implementation Plan: Security and Team (Phase 7)

**Branch**: `008-security-team` | **Date**: 2026-11-30 | **Spec**: [spec.md](spec.md)
**Input**: Feature specification from `specs/008-security-team/spec.md`

## Summary

CheapSequencer's settings, built with the user's four decisions:

- **Sessions** (R1):
  - from Supabase Auth's own session records;
  - signed out by deleting the person's own rows;
  - refused at once by a per-request check of the token's `session_id`.
- **Webhooks** (R2):
  - an outbox: events are queued in the caller's transaction;
  - delivered by a beat task with signed requests and retries;
  - secrets in Vault (newly approved).
- **API keys** (R3):
  - hashed at rest;
  - accepted only by a GET-only `external` router behind the existing server secret.
- **Team** (R4): a read list for everyone. Changes go through the existing admin-only user endpoints.

## Technical Context

**Language/Version**: Python 3.14 (backend, harness); TypeScript with Next.js 16.4.3 and React 19.3 (dashboard; versions unchanged)

**Primary Dependencies**: existing FastAPI 0.162, SQLAlchemy 2.1 async + asyncpg, Alembic 1.20, httpx (already a backend dependency), Celery (beat), shadcn/Radix; no new packages

**Storage**:
- Supabase Postgres, migration `0053_eo_security_team`: `eo_webhook_endpoints`, `eo_webhook_deliveries` and `eo_api_keys`.
- Reads and deletes in `auth.sessions` (own rows only).
- Vault (webhook secrets).

**Testing**: E2E harness (GreenMail, local Supabase Auth, a local webhook receiver; pytest + httpx, Playwright); backend unit tests for signing, retry waits, URL rule and key hashing; frontend node/tsc/eslint

**Target Platform**: Linux server (API, Celery worker and beat) and the web dashboard; local development on Windows

**Project Type**: web application (existing backend and frontend folders)

**Performance Goals**:
- The session check is one primary-key lookup per protected request (about 1 ms).
- Webhook emit is one insert per subscribed endpoint, inside the existing transaction.
- A delivery pass handles up to 100 deliveries, with a 10 s timeout each.

**Constraints**:
- Sending and reading never wait on webhooks.
- Keys can't change anything.
- Secrets are never readable after creation.
- Only the caller's own sessions.
- Short harness runs.

**Scale/Scope**:
- Backend: one migration; services `sessions.py`, `webhooks_out.py` and `api_keys.py`; routers `security.py` (sessions, team, webhooks, API keys) and `external.py`; and hooks in `auth`/`dependencies`, `own_sending.read_inboxes`, `inbox` (tags, unsubscribe), `routers/unsubscribe`, `celery_app`/`tasks`/`jobs`, `vault`.
- Dashboard: four Settings tabs.
- Harness: the hook receiver, a tick, 5 backend files and 1 browser file.

## Constitution Check

The gates come from `CLAUDE.md` and the user's standing decisions; the constitution file is still the template.

| # | Gate | Before | After design |
|---|---|---|---|
| G1 | Python stack only | PASS | PASS |
| G2 | Next.js 16.4.3; no new packages | PASS | PASS: httpx and Celery already present |
| G3 | Only the sending dashboard changes; CheapSequencer untouched | EXCEPTION (user-approved) | PASS within the exception: a per-request session check in `get_current_user`; team reads existing user tables; `auth.sessions` own rows only |
| G4 | Tracking off | PASS | PASS: webhooks report replies, bounces and unsubscribes only, never opens or clicks |
| G5 | No OAuth | PASS | PASS |
| G6 | Tests first, real services locally, no paid calls | PASS | PASS: local receiver, local Supabase Auth |
| G7 | No secrets exposed | PASS | PASS: keys hashed, webhook secrets in Vault, both shown once |
| G8 | Smallest viable diff | PASS | PASS: reuses user endpoints, the signing scheme, the services |
| G9 | No pushes or commits unless asked | PASS | PASS |
| G10 | No invented contracts | PASS | PASS: `contracts/api.md` |
| G11 | Vault use approved | PASS (2026-11-30) | PASS: the new prefix is documented in `vault.py` |

## Project Structure

```text
email-outreacher-backend-master/
├── migrations/versions/0053_eo_security_team.py         # new
├── models.py                                           # WebhookEndpoint, WebhookDelivery, ApiKey
├── services/auth.py                                    # TokenClaims.session_id
├── dependencies.py                                     # session check in get_current_user; require_api_key
├── services/sessions.py, webhooks_out.py, api_keys.py  # new
├── services/vault.py                                   # webhook prefix (approved 2026-11-30)
├── services/own_sending.py, services/inbox.py, routers/unsubscribe.py   # emit(...) calls
├── routers/security.py, routers/external.py            # new
├── main.py                                             # mount both routers
├── celery_app.py, tasks.py, jobs.py                    # own-webhooks beat task
├── config.py                                           # WEBHOOKS_ALLOW_HTTP
└── tests/test_webhook_signing.py, test_api_key_format.py   # new unit tests

email-outreacher-master/
├── app/config/settings/page.tsx                        # tabs: Security, Team, API, Webhooks
├── components/config/security/{sessions,team,api-keys,webhooks}.tsx   # new
└── lib/config-api.ts                                   # types and calls

e2e/
├── harness/hook_receiver.py, harness/__main__.py (tick hooks, hooks-url), harness/ticks.py (run_hooks)
├── backend/test_migration_0053.py, test_sessions.py, test_webhooks_out.py, test_api_keys.py, test_team.py
└── browser/tests/security-team.spec.ts
```

## Risks

- **Session check on every request**: about 1 ms. If `auth.sessions` isn't readable by the API's database role in
  production, everyone would be refused. Mitigation: the check treats a permission error as "unknown" and lets the
  request through (logged). The runbook (point 4) verifies the grant.
- **Webhook storms**: a bulk unsubscribe makes many deliveries. They're capped at 100 per pass and spread over passes.
- **The key rate limit is per process**: documented. A real shared limit would need Redis, which is left for later.

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
|---|---|---|
| G3: touching sign-in (the session check) | The user chose immediate sign-out of other sessions | Refresh-token-only revocation leaves sessions alive for up to an hour (the user rejected it) |
